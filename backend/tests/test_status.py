"""status.json: experiment tasks are "running"; this tool's own services, timers and the idle scheduler loop are
listed apart as services and never counted (review 2026-11-30: the page said 5 tasks were running while none was)."""
from flowgraph import status

LIST_UNITS = "\n".join([
    "attpatt-flow-refresh-status.service loaded active running /py -m flowgraph status --out-root /data/out --out x",
    "attpatt-flow-refresh-status.timer loaded active waiting /py -m flowgraph status",
    "attpatt-flow-refresh.timer loaded active waiting /py -m flowgraph refresh",
    "attpatt-flow-sched.service loaded active running /py -m flowgraph run --allow-gpu 1 --root /data/out",
    "attpatt-flow-web.service loaded active running /py -m flowgraph serve --host h --port 1",
    "attpatt-flow-0123456789ab.service loaded active running bash prefill.sh /data/out/pf/run_a card 3",
    "attpatt-sample-ma-dsa_test-testb11.service loaded active running bash launch.sh /data/out/gc/ma_testb11",
    "attpatt-testb-card2b.service loaded active running bash chain.sh /data/out/gc2",
])


def fake_run(cmd, timeout=20):
    if cmd[0] == "systemctl":
        return LIST_UNITS
    return ""


def test_services_are_listed_apart_and_not_counted(monkeypatch):
    monkeypatch.setattr(status, "_run", fake_run)
    st = status.collect("/data/out")
    running = [u["unit"] for u in st["running"]]
    assert running == ["attpatt-flow-0123456789ab", "attpatt-sample-ma-dsa_test-testb11", "attpatt-testb-card2b"]
    services = {u["unit"]: u["type"] for u in st["services"]}
    assert services == {"attpatt-flow-refresh-status": "service", "attpatt-flow-refresh-status.timer": "timer",
                        "attpatt-flow-refresh.timer": "timer", "attpatt-flow-sched": "service",
                        "attpatt-flow-web": "service"}
    sched_task = st["running"][0]
    assert sched_task["paths"] == ["pf/run_a"]


def test_tool_prefix_comes_from_the_scheduler_config(monkeypatch):
    monkeypatch.setattr(status, "_run", fake_run)
    st = status.collect("/data/out", tool_prefix="attpatt-other-")
    # with another tool prefix nothing here is a service except the timers
    assert {u["unit"] for u in st["services"]} == {"attpatt-flow-refresh-status.timer", "attpatt-flow-refresh.timer"}
