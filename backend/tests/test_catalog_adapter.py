"""sqlite catalog round trip; the AttPatt adapter agrees with its fallback where AttPatt is present."""
import os

import pytest

from flowgraph import attpatt, catalog, scan_out


def test_catalog_roundtrip(out_tree, cfg, tmp_path):
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    db = tmp_path / "cat.sqlite"
    catalog.save(str(db), g, meta={"source": "fixture"})
    g2, meta = catalog.load(str(db))
    assert g2.to_dict() == g.to_dict()
    assert meta["source"] == "fixture"
    catalog.save(str(db), g, meta={"source": "again"})          # replace, not append
    g3, meta3 = catalog.load(str(db))
    assert len(g3.nodes) == len(g.nodes) and meta3["source"] == "again"


def test_fallback_without_attpatt(monkeypatch):
    monkeypatch.delenv("ATTPATT_ROOT", raising=False)
    ad = attpatt.load(None, test_names=["dsa_test"])
    assert ad.source == "fallback"
    assert ad.is_test_name("dsa_test") and ad.is_test_name("x_test") and not ad.is_test_name("dsa_train")
    assert ad.parse_arms("b0=x; r28s0=y") == {"b0": "x", "r28": "y"}
    assert ad.prefill_tag("/o/gc/m_t/s", "/o") == "gc__m_t__s"


@pytest.mark.skipif(not os.environ.get("ATTPATT_ROOT"), reason="needs the AttPatt checkout (ATTPATT_ROOT)")
def test_adapter_matches_fallback_on_attpatt(out_tree):
    real = attpatt.load(os.environ["ATTPATT_ROOT"])
    fb = attpatt.load(None, test_names=list(real.test_names()))
    assert real.source == "attpatt"
    for name in ("gpqa_train", "gpqa_test", "ifeval_trainall", "ifeval_test", "gsm8k_plabel", "diamond_x"):  # the exact name "aime" is a project rule the fallback does not carry
        assert real.is_test_name(name) == fb.is_test_name(name), name
    for arms in ("b0=x; b1=y; r28s0=z", "p2=<eos>;  b0 = q"):
        assert real.parse_arms(arms) == fb.parse_arms(arms)
    md = out_tree / "gc_20260101" / "modela_1b_p2s3" / "dsa_train" / "modela_1b"
    assert real.prefill_tag(str(md.parent), str(out_tree)) == fb.prefill_tag(str(md.parent), str(out_tree))
    s = real.settings(str(md))
    assert s["source"] == "attpatt" and s["key"]
