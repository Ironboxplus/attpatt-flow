"""A real fake prefill executor for scheduler tests (no GPU): reads the run's LightEval details like the rescore and
writes what tmp/irl/v100_answer_rescore.sh leaves behind (log_<model>_0.txt, <model>/rescore_0_0000.parquet).

usage: fake_prefill.py <run suite dir> <out dir> <model> <mode> [sleep seconds]
modes: ok (rows from these answers), wrong (rows from other answers), norows (log says done, no rows), fail (rc 3)"""
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from flowgraph import prefill_check  # noqa: E402


def main() -> int:
    run_dir, out_dir, model, mode = sys.argv[1:5]
    if len(sys.argv) > 5:
        time.sleep(float(sys.argv[5]))
    if mode == "fail":
        print("fake engine failed", flush=True)
        return 3
    os.makedirs(os.path.join(out_dir, model), exist_ok=True)
    answers, _ = prefill_check.run_answers(os.path.join(run_dir, model))
    rows = []
    for (key, arm), outs in sorted(answers.items()):
        toks = outs[0][:128]
        if mode == "wrong":
            toks = [t + 1 for t in toks]
        rows.append({"key": key, "arm": arm, "run": "fake", "action": "b0", "n_out": len(toks),
                     "rank": [1] * len(toks), "top_ids": [x for t in toks for x in (t, -1, -2, -3)]})
    if mode != "norows":
        import pyarrow as pa
        import pyarrow.parquet as pq
        pq.write_table(pa.Table.from_pylist(rows), os.path.join(out_dir, model, "rescore_0_0000.parquet"))
    with open(os.path.join(out_dir, f"log_{model}_0.txt"), "w", encoding="utf-8") as f:
        f.write(f"INFO fake engine on card {os.environ.get('FAKE_CARD', '?')}\n"
                f"[{len(rows)}/{len(rows)}] 100 tok/s; {0 if mode == 'norows' else len(rows)} rows written\ndone\n")
    print(f"fake prefill {mode}: {len(rows)} rows", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
