"""Validator: prefill rows match the answers they describe (synthetic LightEval details + rescore parts)."""
import hashlib
import pathlib

import pytest

pa = pytest.importorskip("pyarrow")
pq = pytest.importorskip("pyarrow.parquet")

from flowgraph import prefill_check as PC  # noqa: E402

K = 4          # top-k in the synthetic rows
CUT = 5        # PREFIX_TOKENS in the synthetic rows


def details(answers_dir: pathlib.Path, answers: dict, shard: str = "m__ds__shard0of1__s11", folder: str = "t1"):
    """answers = {(doc, arm): token list}; one details parquet per arm like LightEval"""
    by_arm: dict[str, list] = {}
    for (doc, arm), toks in answers.items():
        by_arm.setdefault(arm, []).append({
            "doc": {"task_name": f"attpatt_ds__{arm}", "id": str(doc), "query": f"q{doc}"},
            "model_response": {"input": f"prompt of {doc}", "input_tokens": [1, 2, 3], "output_tokens": [toks]},
            "metric": {"m": 1.0}})
    for arm, recs in by_arm.items():
        p = answers_dir / "gen" / shard / "details" / folder / f"details_attpatt_ds__{arm}_0_x.parquet"
        p.parent.mkdir(parents=True, exist_ok=True)
        pq.write_table(pa.Table.from_pylist(recs), str(p))


def key(doc) -> str:
    return hashlib.sha1(f"prompt of {doc}".encode()).hexdigest()


def row(doc, arm, toks, cut=CUT, deep=(), run="m__ds__shard0of1__s11"):
    """a rescore row computed from these answer tokens: rank 1 (token first in top-k), except positions in deep
    (rank K + 3, token not in top-k)"""
    toks = toks[:cut]
    rank, top = [], []
    for i, t in enumerate(toks):
        filler = [1000 + i * 10 + j for j in range(K)]
        if i in deep:
            rank.append(K + 3)
            top += filler
        else:
            rank.append(1)
            top += [t] + filler[:K - 1]
    return {"key": key(doc), "arm": arm, "run": run, "action": "b0", "n_out": len(toks), "rank": rank,
            "top_ids": top}


def rescore(prefill_dir: pathlib.Path, rows: list[dict], part: int = 0, sub: str = "m"):
    p = prefill_dir / sub / f"rescore_0_{part:04d}.parquet"
    p.parent.mkdir(parents=True, exist_ok=True)
    pq.write_table(pa.Table.from_pylist(rows), str(p))


ANS = {(1, "b0"): [5, 6, 7, 8, 9, 10, 11], (1, "b1"): [5, 6, 9], (2, "b0"): [20, 21, 22, 23, 24, 25],
       (2, "b1"): [30, 31, 32, 33, 34, 35, 36, 37]}
OTHER = {(1, "b0"): [5, 6, 70, 80, 90, 10, 11], (1, "b1"): [5, 6, 9], (2, "b0"): [20, 21, 22, 23],
         (2, "b1"): [30, 31, 32, 33, 34, 35, 36, 37]}


@pytest.fixture()
def run(tmp_path):
    a = tmp_path / "out" / "gc" / "m_testb11" / "ds" / "m"
    details(a, ANS)
    return {"answers": a, "prefill": tmp_path / "out" / "pr" / "gc__m_testb11__ds"}


def test_rows_from_the_same_answers_match(run):
    rescore(run["prefill"], [row(d, arm, t, deep=(3,)) for (d, arm), t in ANS.items()])
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "match", r
    assert (r["rows"], r["answers"], r["matched"], r["mismatched"], r["extra"], r["missing"]) == (4, 4, 4, 0, 0, 0)
    assert r["cut"] == CUT and r["positions"] == 5 + 3 + 5 + 5


def test_rows_from_other_answers_are_a_mismatch(run):
    rescore(run["prefill"], [row(d, arm, t) for (d, arm), t in OTHER.items()])
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "mismatch" and "rows from other answers" in r["reason"]
    assert r["matched"] == 2 and r["mismatched"] == 2          # (1, b0) differs in tokens, (2, b0) in length
    assert any("positions disagree" in e for e in r["examples"])
    assert any("n_out" in e for e in r["examples"])


def test_rows_for_pairs_the_run_does_not_have_are_a_mismatch(run):
    rows = [row(d, arm, t) for (d, arm), t in ANS.items()] + [row(9, "b0", [1, 2, 3])]
    rescore(run["prefill"], rows)
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "mismatch" and r["extra"] == 1 and r["matched"] == 4


def test_missing_rows_are_partial(run):
    rescore(run["prefill"], [row(d, arm, t) for (d, arm), t in ANS.items() if d == 1])
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "partial" and r["missing"] == 2 and r["matched"] == 2


def test_one_disagreeing_position_is_tolerated_and_counted(run):
    rows = [row(d, arm, t) for (d, arm), t in ANS.items()]
    rows[0]["rank"][2] = K + 5                                 # token in top-k but rank says outside: a tie
    rescore(run["prefill"], rows)
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "match" and r["tie_tolerated"] == 1
    rows[0]["rank"][3] = K + 5
    rescore(run["prefill"], rows)
    assert PC.check(str(run["prefill"]), str(run["answers"]))["verdict"] == "mismatch"


def test_rows_spread_over_parts_and_answers_in_two_folders(run):
    details(run["answers"], {(1, "b0"): [5, 6, 7, 8, 9, 10, 11]}, folder="t2")      # answered twice, same tokens
    rows = [row(d, arm, t) for (d, arm), t in ANS.items()]
    rescore(run["prefill"], rows[:2], 0)
    rescore(run["prefill"], rows[2:], 1)
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "match" and r["rows"] == 4 and r["duplicate_answers"] == 1


def test_no_answers_here(tmp_path):
    p = tmp_path / "pr" / "x"
    rescore(p, [row(1, "b0", [1, 2])])
    r = PC.check(str(p), str(tmp_path / "nowhere"))
    assert r["verdict"] == "no_answers" and r["rows"] == 1


def test_unreadable_rows_are_unknown(run):
    p = run["prefill"] / "m" / "rescore_0_0000.parquet"
    p.parent.mkdir(parents=True)
    p.write_bytes(b"PAR1fakePAR1")
    r = PC.check(str(run["prefill"]), str(run["answers"]))
    assert r["verdict"] == "unknown" and "rows unreadable" in r["reason"]


def test_check_writes_nothing(run, snapshot):
    rescore(run["prefill"], [row(d, arm, t) for (d, arm), t in ANS.items()])
    root = run["prefill"].parent.parent
    before = snapshot(root)
    PC.check(str(run["prefill"]), str(run["answers"]))
    assert snapshot(root) == before
