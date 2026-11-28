"""Journal: split by "## " headings, match names to nodes, attach notes and verdicts."""
from flowgraph import build, journal, scan_out


def test_split_entries_with_times_and_lines(journals):
    entries = journal.split(str(journals[0]))
    assert [e.title for e in entries] == ["first runs", "router read", "probe"]
    assert entries[0].time == "2026-01-01T10:00:00Z"
    assert entries[2].time == "2026-01-03T00:00:00Z"
    assert entries[0].line == 3
    b = journal.split(str(journals[1]))
    assert b[0].title == "note on bench" and b[0].time == "2026-01-04T09:30:00Z"


def test_tokens_expand_braces_and_keep_paths():
    toks = journal.tokens("x rt/v4_m_dsa_test_test1{1,2}.read.json and run_s{1..3}x and unit attpatt-sample-m-d-p2")
    assert "v4_m_dsa_test_test11.read.json" in toks and "v4_m_dsa_test_test12.read.json" in toks
    assert {"run_s1x", "run_s2x", "run_s3x"} <= toks
    assert "attpatt-sample-m-d-p2" in toks


def test_match_attaches_notes_and_verdicts(out_tree, cfg, journals):
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    stats = journal.attach(g, [str(p) for p in journals])
    by = {n.label: n for n in g.nodes.values()}
    run = by["modela_1b_p2s3/dsa_train"]
    assert any(nt["title"] == "first runs" and nt["source"].endswith("log_a.md:3") for nt in run.notes)
    pf = by["gc_20260101__modela_1b_p2s3__dsa_train"]
    assert pf.notes
    read = by["v4_modela_1b_dsa_test_test11"]
    assert read.notes and read.verdict
    assert any("登记规则" in v["text"] for v in read.verdict)
    assert any("判定" in v["text"] for v in read.verdict)
    assert all(":" in v["source"] for v in read.verdict)
    assert by["probe_20260103/prune.json"].notes
    assert by["bench_20260105"].notes
    assert stats["entries"] == 4
    assert stats["matched_entries"] == 4
    assert 0 < stats["match_rate"] <= 1
    assert "xyz_unknown_dir" in stats["unmatched_tokens_sample"] or stats["unmatched_tokens"] >= 1


def test_cell_notes_from_display_names(out_tree, cfg, tmp_path):
    p = tmp_path / "j.md"
    p.write_text("## 2026-01-06 10:00 UTC Model-A DSA read is positive\n- text\n## 2026-01-07 other\n- x\n",
                 encoding="utf-8")
    cfg["display_names"] = {"modela_1b": ["Model-A"]}
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    journal.attach(g, [str(p)], cfg)
    cn = g.meta["cell_notes"]
    assert list(cn) == ["modela_1b|dsa"]
    assert cn["modela_1b|dsa"][0]["source"] == "j.md:1"


def test_file_name_under_another_directory_does_not_match(out_tree, cfg, tmp_path):
    p = tmp_path / "j.md"
    p.write_text("## 2026-01-08 other dir\n- see elsewhere_20260101/v4_modela_1b_dsa_test_test11.read.json\n"
                 "## 2026-01-09 copy dir\n- see rt_20260101/v4_modela_1b_dsa_test_test11.read.json\n",
                 encoding="utf-8")
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    journal.attach(g, [str(p)])
    read = next(n for n in g.nodes.values() if n.label == "v4_modela_1b_dsa_test_test11")
    assert [nt["title"] for nt in read.notes] == ["copy dir"]


def test_generic_names_do_not_match(out_tree, cfg, tmp_path):
    p = tmp_path / "j.md"
    p.write_text("## 2026-01-05 generic\n- modela_1b dsa_train b0 done\n", encoding="utf-8")
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    journal.attach(g, [str(p)])
    assert not any(n.notes for n in g.nodes.values())


def test_journal_entries_become_events(out_tree, cfg, journals):
    g = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    journal.attach(g, [str(p) for p in journals])
    ev = [e for e in g.events if e["kind"] == "journal"]
    assert len(ev) == 4


def test_build_merges_and_dedups_foreign_reads(out_tree, local_repo, cfg, journals):
    from flowgraph import scan_local
    a = scan_out.inventory(str(out_tree), cfg, adapter=None, proc_cmdlines=[])
    b = scan_local.inventory(str(local_repo), cfg)
    g, stats = build.build([a.to_dict(), b.to_dict()], cfg, [str(p) for p in journals])
    reads = [n for n in g.nodes.values() if n.kind == "read" and n.label == "v4_modela_1b_dsa_test_test11"]
    assert len(reads) == 1 and reads[0].status == "ok"          # the box-a copy of the foreign list folded in
    assert any("reads_20260101" in p for p in reads[0].paths)
    assert any(n.label == "v4_modelb_2b_dsb_test_test12" and n.status == "foreign" for n in g.nodes.values())
    assert g.problems() == []
    assert stats["journal"]["entries"] == 4
    assert "dir_notes" in g.meta and "cell_notes" in g.meta     # build must not drop what attach recorded
