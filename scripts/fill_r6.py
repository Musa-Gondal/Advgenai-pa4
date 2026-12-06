"""Fill the R6 count table in report.md from Musa's labels in artifacts/mast_audit.csv (counts only)."""
import csv, re
from collections import Counter
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
rows = list(csv.DictReader(open(ROOT / "artifacts" / "mast_audit.csv", encoding="utf-8")))
ids = Counter()
for r in rows:
    for x in re.split(r"[;,\s]+", (r.get("mast_failure_modes") or "").strip()):
        if x and x.lower() != "none":
            ids[x.upper()] += 1
groups = [("System design issues (FM-1.x)", "FM-1."), ("Inter-agent misalignment (FM-2.x)", "FM-2."),
          ("Task verification (FM-3.x)", "FM-3.")]
table = ["| MAST group | Failure modes seen (IDs, count) | Count |", "|---|---|---|"]
for name, pre in groups:
    seen = sorted((k, v) for k, v in ids.items() if k.startswith(pre))
    table.append(f"| {name} | {', '.join(f'{k} ×{v}' for k, v in seen) or 'none'} | {sum(v for _, v in seen)} |")
n_none = sum(1 for r in rows if (r.get("mast_failure_modes") or "").strip().lower() == "none")
table.append(f"\n{len(rows)} transcripts labelled ({sum(r['solved'] == 'false' for r in rows)} unsolved); "
             f"{n_none} labelled `none`.")
p = ROOT / "report.md"
s = p.read_text(encoding="utf-8")
start = s.index("| MAST group |")
end = s.index("\n\n", s.index("| Task verification (FM-3.x)", start))
s = s[:start] + "\n".join(table) + s[end:]
p.write_text(s, encoding="utf-8")
print("\n".join(table))
