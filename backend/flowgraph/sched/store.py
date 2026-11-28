"""The scheduler's catalog (sqlite in the work directory): requests, arrows with their state, card claims, idle timers.

An arrow is submitted at most once per attempt: mark_submitted() writes the record (state submitted, attempts + 1, card
claim) in one transaction before any unit is started; a crash between the record and the unit leaves a record whose
unit never ran, which the next round reports as failed instead of starting it again.

Arrow states: planned (waiting for inputs / a card), submitted (record written, unit starting), running, done, failed,
blocked (an input arrow failed), cancelled."""
from __future__ import annotations

import json
import os
import sqlite3

STATES = ("planned", "submitted", "running", "done", "failed", "blocked", "cancelled")
_RUNTIME = {"id", "request", "state", "attempts", "unit", "card", "created_at", "submitted_at", "started_at",
            "ended_at", "reason", "dir", "check", "log_tail", "retry_reasons"}

SCHEMA = """
create table if not exists requests (id text primary key, path text not null, sha256 text not null, kind text not null,
                                     state text not null, submitted_at real not null, body text not null);
create table if not exists arrows (id text primary key, request text not null, seed integer, type text not null,
                                   state text not null, attempts integer not null default 0, unit text, card integer,
                                   created_at real not null, submitted_at real, started_at real, ended_at real,
                                   reason text, spec text not null, extra text not null default '{}');
create table if not exists claims (card integer primary key, arrow text not null, at real not null);
create table if not exists idle (card integer primary key, since real not null, last_alarm real);
"""


class Store:
    def __init__(self, path: str):
        self.path = path
        self.root = os.path.dirname(os.path.abspath(path))
        os.makedirs(self.root, exist_ok=True)
        self.con = sqlite3.connect(path, timeout=30)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(SCHEMA)

    def close(self) -> None:
        self.con.close()

    # ------------------------------------------------------------------ requests
    def add_request(self, req, now: float) -> str:
        rid = "r_" + req.sha256[:16]
        with self.con:
            self.con.execute("insert or ignore into requests values (?,?,?,?,?,?,?)",
                             (rid, req.path, req.sha256, req.kind, "active", now,
                              json.dumps(req.spec, ensure_ascii=False, sort_keys=True, default=str)))
        return rid

    def request(self, rid: str) -> dict | None:
        r = self.con.execute("select * from requests where id=?", (rid,)).fetchone()
        return dict(r) if r else None

    def set_request_state(self, rid: str, state: str) -> None:
        with self.con:
            self.con.execute("update requests set state=? where id=?", (state, rid))

    # ------------------------------------------------------------------ arrows
    def add_arrows(self, rid: str, arrows: list[dict], now: float) -> tuple[int, int]:
        """(new, already there): an arrow id already in the catalog is never added again"""
        new = old = 0
        with self.con:
            for a in arrows:
                spec = {k: v for k, v in a.items() if k not in _RUNTIME}
                cur = self.con.execute("insert or ignore into arrows (id, request, seed, type, state, created_at, spec) "
                                       "values (?,?,?,?,?,?,?)",
                                       (a["id"], rid, a.get("seed"), a["type"], "planned", now,
                                        json.dumps(spec, ensure_ascii=False, sort_keys=True, default=str)))
                new += cur.rowcount
                old += 1 - cur.rowcount
        return new, old

    def _row(self, r) -> dict:
        d = json.loads(r["spec"])
        d.update({k: r[k] for k in ("id", "request", "state", "attempts", "unit", "card", "created_at", "submitted_at",
                                    "started_at", "ended_at", "reason")})
        d.update(json.loads(r["extra"] or "{}"))
        d.setdefault("retry_reasons", [])
        d["dir"] = os.path.join(self.root, "arrows", r["id"])
        return d

    def arrows(self, states: tuple[str, ...] | None = None) -> list[dict]:
        rows = self.con.execute("select * from arrows order by created_at, id").fetchall()
        out = [self._row(r) for r in rows]
        return [a for a in out if states is None or a["state"] in states]

    def arrow(self, aid: str) -> dict | None:
        r = self.con.execute("select * from arrows where id=?", (aid,)).fetchone()
        return self._row(r) if r else None

    def _extra(self, aid: str, **kw) -> None:
        r = self.con.execute("select extra from arrows where id=?", (aid,)).fetchone()
        e = json.loads(r["extra"] or "{}")
        e.update(kw)
        self.con.execute("update arrows set extra=? where id=?", (json.dumps(e, ensure_ascii=False, default=str), aid))

    def mark_submitted(self, aid: str, card: int, unit: str, now: float) -> None:
        """the record before the unit: state submitted, attempts + 1, the card claimed"""
        with self.con:
            cur = self.con.execute("update arrows set state='submitted', attempts=attempts+1, unit=?, card=?, "
                                   "submitted_at=?, started_at=null, ended_at=null, reason=null "
                                   "where id=? and state='planned'", (unit, card, now, aid))
            if cur.rowcount != 1:
                raise RuntimeError(f"{aid} is not planned: not submitted again")
            self.con.execute("insert or replace into claims values (?,?,?)", (card, aid, now))

    def set_running(self, aid: str, now: float) -> None:
        with self.con:
            self.con.execute("update arrows set state='running', started_at=coalesce(started_at, ?) "
                             "where id=? and state='submitted'", (now, aid))

    def finish(self, aid: str, state: str, now: float, reason: str | None = None, **extra) -> None:
        with self.con:
            self.con.execute("update arrows set state=?, ended_at=?, reason=? where id=?", (state, now, reason, aid))
            self._extra(aid, **extra)
            self.con.execute("delete from claims where arrow=?", (aid,))

    def set_state(self, aid: str, state: str, reason: str | None = None) -> None:
        with self.con:
            self.con.execute("update arrows set state=?, reason=? where id=?", (state, reason, aid))

    def add_retry_reason(self, aid: str, reason: str) -> None:
        a = self.arrow(aid)
        with self.con:
            self._extra(aid, retry_reasons=a["retry_reasons"] + [reason])

    # ------------------------------------------------------------------ claims, idle
    def claim(self, card: int, aid: str, now: float) -> None:
        with self.con:
            self.con.execute("insert or replace into claims values (?,?,?)", (card, aid, now))

    def claims(self, now: float, grace: float = 180) -> dict[int, str]:
        """cards claimed by the scheduler within the grace time (an engine takes a while to show memory)"""
        rows = self.con.execute("select * from claims").fetchall()
        return {r["card"]: r["arrow"] for r in rows if now - r["at"] < grace}

    def claim_ages(self, now: float) -> dict[int, tuple[str, float]]:
        return {r["card"]: (r["arrow"], now - r["at"]) for r in self.con.execute("select * from claims").fetchall()}

    def idle_get(self) -> dict[int, dict]:
        return {r["card"]: dict(r) for r in self.con.execute("select * from idle").fetchall()}

    def idle_set(self, card: int, since: float, last_alarm: float | None) -> None:
        with self.con:
            self.con.execute("insert or replace into idle values (?,?,?)", (card, since, last_alarm))

    def idle_clear(self, card: int) -> None:
        with self.con:
            self.con.execute("delete from idle where card=?", (card,))
