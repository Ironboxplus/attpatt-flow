"""Settings of old-layout answer runs: the arms file up the tree filtered by the arms that ran, the launch command
when there is no results json, the tasks' generation size, and why a setting stays unread."""
import json
import os
import pathlib

import pytest

from conftest import _j, _w
from flowgraph import experiments, scan_out, settings

GEN = {"temperature": 1.0, "top_p": 0.95, "top_k": 64}
TPL = {"system_prompt": None, "chat_template": "model", "add_special_tokens": True}


def _model(tmp: pathlib.Path, name: str = "ma") -> pathlib.Path:
    mdir = tmp / "models" / name
    if not (mdir / "generation_config.json").exists():
        _j(mdir / "generation_config.json", GEN)
    return mdir


def _results(shard: pathlib.Path, mdir: pathlib.Path, arms: list[str], suite: str = "dsa", mnt=32768, tasks=None):
    gp = dict(GEN, max_new_tokens=mnt, min_p=None, seed=None)
    names = [f"{suite}__{a}|0" for a in arms]
    _j(shard / "results" / "m" / "results_1.json", {
        "config_general": {"model_name": str(mdir), "model_config": {
            "generation_parameters": gp, "system_prompt": None, "override_chat_template": None,
            "add_special_tokens": True}},
        "results": {n: {"acc": 0.5} for n in names},
        "config_tasks": tasks if tasks is not None else {n: {"generation_size": 32768} for n in names}})


def _log(path: pathlib.Path, mdir: pathlib.Path, arms: list[str], suite: str = "dsa", temp: float = 1.0):
    tasks = ",".join(f"{suite}__{a}|0" for a in arms)
    _w(path, f"TASK_SPEC: {tasks}\nMODEL_ARGS: model_name={mdir}\n"
             f"COMMAND: /venvs/box-a/py -m lighteval vllm model_name={mdir},dtype=float16,seed=0,"
             f"generation_parameters={{temperature:{temp},top_p:0.95,top_k:64,max_new_tokens:32768}} {tasks}\n"
             "INFO done\n")


def _inv(out, cfg):
    return scan_out.inventory(str(out), cfg, adapter=None, proc_cmdlines=[])


def _answers(g, path):
    return next(n for n in g.nodes.values() if n.kind == "answers" and path in n.paths)


def test_arms_file_at_the_run_root_filtered_by_the_arms_the_command_ran(tmp_path, cfg):
    out, mdir = tmp_path / "out", _model(tmp_path)
    run = out / "pilot_20260101"
    _w(run / "arms.txt", "b0=BaselineStrategy:EOS;r28s0=recipe:pad_a;r29s0=recipe:pad_b;b1=BaselineStrategy:EOS")
    shard = run / "half_a" / "modela_1b__dsa_train__shard0of2__s0"
    _results(shard, mdir, ["b0", "r28s0"])
    _log(run / "half_a" / "logs" / f"{shard.name}.log", mdir, ["b0", "r28s0"])
    n = _answers(_inv(out, cfg), "pilot_20260101/half_a/modela_1b__dsa_train__shard0of2__s0")
    arms = n.setting["arms"]
    assert arms["value"] == ["BaselineStrategy:EOS ×1", "recipe:pad_a ×1"]
    assert arms["from"].startswith("pilot_20260101/arms.txt filtered by ")
    assert "pilot_20260101/half_a/logs/modela_1b__dsa_train__shard0of2__s0.log:3 (COMMAND)" in arms["from"]


def test_per_shard_arms_files_beside_the_shards_are_joined(tmp_path, cfg):
    out, mdir = tmp_path / "out", _model(tmp_path)
    side = out / "screen_x" / "modela_1b" / "train"
    _w(side.parent / "arms_b0.txt", "b0=BaselineStrategy:EOS")
    for k, arms in ((0, {"b0": "BaselineStrategy:EOS", "r18": "recipe:pad_a"}),
                    (1, {"b0": "BaselineStrategy:EOS", "r16": "recipe:pad_c"})):
        _w(side / f"arms_shard{k}.txt", ";".join(f"{a}={s}" for a, s in arms.items()))
        shard = side / f"modela_1b__dsa_train__shard{k}of2__s0"
        _results(shard, mdir, list(arms))
        _log(side / "logs" / f"{shard.name}.log", mdir, list(arms))
    n = _answers(_inv(out, cfg), "screen_x/modela_1b/train/modela_1b__dsa_train__shard0of2__s0")
    assert n.setting["arms"]["value"] == ["BaselineStrategy:EOS ×1", "recipe:pad_a ×1", "recipe:pad_c ×1"]
    assert n.setting["arms"]["from"].startswith("screen_x/modela_1b/train/arms_shard0.txt filtered by ")
    assert "(+1 shards, 2 arms files)" in n.setting["arms"]["from"]


def test_census_table_outside_the_layout_reads_the_runs_under_it(tmp_path, cfg):
    out, mdir = tmp_path / "out", _model(tmp_path)
    mdl = out / "seedp" / "modela_1b"
    _w(mdl / "arms.txt", "b0=BaselineStrategy:EOS;p2=recipe:pad_a;p3=recipe:pad_b")
    _w(mdl / "census.parquet", data=b"PAR1fakePAR1")
    _results(mdl / "gen" / "modela_1b__dsa__shard0of1__s0", mdir, ["b0", "p2"])     # no log: the results' tasks
    n = _answers(_inv(out, cfg), "seedp/modela_1b")
    s = n.setting
    assert s["arms"]["value"] == ["BaselineStrategy:EOS ×1", "recipe:pad_a ×1"]
    assert s["arms"]["from"].startswith("seedp/modela_1b/arms.txt filtered by task names in seedp/modela_1b/gen/")
    assert s["decode"]["value"] == "sample" and s["sampling"]["value"] == "model"
    assert s["max_new_tokens"]["value"] == 32768 and s["template"]["value"] == TPL


def test_launch_command_when_the_shard_has_no_results_json(tmp_path, cfg):
    out, mdir = tmp_path / "out", _model(tmp_path)
    mdl = out / "gc_20260101" / "modela_1b_t11" / "dsa_test" / "modela_1b"
    _w(mdl / "arms.txt", "b0=BaselineStrategy:EOS;p2=recipe:pad_a")
    _w(mdl / "nshards.txt", "1")
    _log(mdl / "gen" / "logs" / "modela_1b__dsa_test__shard0of1__s11.log", mdir, ["b0", "p2"], temp=0)
    n = _answers(_inv(out, cfg), "gc_20260101/modela_1b_t11/dsa_test/modela_1b")
    s = n.setting
    src = "gc_20260101/modela_1b_t11/dsa_test/modela_1b/gen/logs/modela_1b__dsa_test__shard0of1__s11.log:3 (COMMAND)"
    assert s["decode"] == {"value": "greedy", "from": src}
    assert s["sampling"]["value"] == "greedy" and s["max_new_tokens"]["value"] == 32768
    assert s["template"]["value"] == TPL
    assert s["template"]["from"] == src + " + LightEval defaults for system_prompt, override_chat_template, add_special_tokens"


def test_unset_max_new_tokens_is_the_tasks_generation_size(tmp_path):
    out, mdir = tmp_path / "out", _model(tmp_path)
    shard = out / "regrade_20260101" / "modela_1b__dsa_test__shard0of1__s0"
    _results(shard, mdir, ["b0"], mnt=None, tasks={"dsa__b0|0": {"generation_size": 4096}})
    f = settings.answers_fields(str(shard), str(out), {"b0": "BaselineStrategy:EOS"}, "regrade_20260101/arms.txt")
    assert f["max_new_tokens"]["value"] == 4096
    assert f["max_new_tokens"]["from"].endswith("(max_new_tokens unset: the tasks' generation_size)")


def test_unread_settings_say_which_kind_of_missing(tmp_path, cfg):
    out = tmp_path / "out"
    plan = out / "vs_20260101" / "dsa_test" / "modela_1b"           # planned, never launched
    _w(plan / "arms.txt", "b0=BaselineStrategy:EOS")
    _w(plan / "nshards.txt", "2")
    _w(out / "adopted_20260101" / "ours" / "modela_1b" / "census.parquet", data=b"PAR1fakePAR1")
    _w(out / "adopted_20260101" / "ours" / "modela_1b" / "dump.log", "x")
    g = _inv(out, cfg)
    a, b = _answers(g, "vs_20260101/dsa_test/modela_1b"), _answers(g, "adopted_20260101/ours/modela_1b")
    assert a.setting["decode"]["value"] is None and a.setting["decode"]["why"].startswith("没启动或 dry run")
    assert b.setting["arms"]["why"].startswith("收编来的结果表")
    res = experiments.group(g, json.loads(json.dumps(cfg)))
    ea = next(e for e in res["experiments"] if a.id in e["members"])
    eb = next(e for e in res["experiments"] if b.id in e["members"])
    assert any(x.startswith("设置未读到") and "没启动或 dry run" in x for x in ea["issues"])
    assert any(x.startswith("设置未读到") and "收编来的结果表" in x for x in eb["issues"])


@pytest.mark.skipif(os.name == "nt", reason="LightEval details names contain a pipe, not allowed on Windows")
def test_without_log_or_results_the_details_file_names_tell_the_arms_that_ran(tmp_path, cfg):
    out = tmp_path / "out"
    run = out / "old_20260101"
    _w(run / "arms.txt", "b0=BaselineStrategy:EOS;p2=recipe:pad_a;p3=recipe:pad_b")
    shard = run / "modela_1b__dsa_test__shard0of1__s0"
    _w(shard / "details" / "m" / "t1" / "details_dsa__p3|0_t1.parquet", data=b"PAR1fakePAR1")
    _w(shard / "details" / "m" / "t1" / "details_dsa__b0|0_t1.parquet", data=b"PAR1fakePAR1")
    n = _answers(_inv(out, cfg), "old_20260101/modela_1b__dsa_test__shard0of1__s0")
    assert n.setting["arms"] == {"value": ["BaselineStrategy:EOS ×1", "recipe:pad_b ×1"],
                                 "from": "old_20260101/arms.txt filtered by details file names"}
    assert n.setting["decode"]["why"].startswith("没跑完或日志不在")
