"""Merge Modal output folders into artifacts/ and write summary.json (the notebook's summary cell).

    python scripts/merge_outputs.py modal_out/main modal_out/ablations modal_out/faults [--dest artifacts] [--k 3]

Each folder holds results.jsonl and transcripts/ from one `modal run ... --out <name>`. Rows are concatenated
(a finished row wins over an error row for the same job_id), transcripts are copied, summary.json is rebuilt.
"""
import argparse
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pa4 import experiments as X  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="+")
    ap.add_argument("--dest", default=str(ROOT / "artifacts"))
    ap.add_argument("--k", type=int, default=3)
    a = ap.parse_args()
    dest = Path(a.dest)
    (dest / "transcripts").mkdir(parents=True, exist_ok=True)
    finished, errors = {}, {}
    for folder in map(Path, a.folders):
        res = folder / "results.jsonl"
        if not res.is_file():
            print(f"skip {folder}: no results.jsonl")
            continue
        for line in res.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            (finished if "solved" in row else errors)[row["job_id"]] = row
        for t in (folder / "transcripts").glob("*.json"):
            shutil.copy(t, dest / "transcripts" / t.name)
        if (folder / "vllm.log").is_file():
            shutil.copy(folder / "vllm.log", dest / f"vllm_{folder.name}.log")
    rows = list(finished.values()) + [r for j, r in errors.items() if j not in finished]
    with open(dest / "results.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, default=str) + "\n")
    summary = {"by_config": X.summarize(rows, k=a.k)}
    for x, y in [("team", "solo"), ("team", "solo_matched"), ("solo", "solo_naive_tools"), ("solo", "solo_noverify"),
                 ("solo", "solo_mcp")]:
        if any(r.get("config") == x for r in rows) and any(r.get("config") == y for r in rows):
            summary[f"{x}_vs_{y}"] = X.compare(rows, x, y)
    (dest / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(f"{len(finished)} finished rows, {len([j for j in errors if j not in finished])} unfinished (errors)")
    for c, s in summary["by_config"].items():
        print(f"{c:<22} pass@1={s['pass@1']:.2f} ci={tuple(round(v, 2) for v in s['pass@1_ci95'])} "
              f"tok/attempt={s['tokens_per_attempt']} attempts={s['attempts']} ends={s['ends']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
