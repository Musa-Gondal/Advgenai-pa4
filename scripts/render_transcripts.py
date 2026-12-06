"""Render team transcripts as readable text with numbered model calls, for the hand-labelled MAST audit (R6).

    python scripts/render_transcripts.py            # every job in artifacts/mast_audit.csv -> audit_views/

Formatting only: the labels in mast_audit.csv are yours to write.
"""
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pa4 import team as T  # noqa: E402

NAMES = {" ".join(p.split()[:4]): n for n, p in
         [("Supervisor", T.SUPERVISOR_PROMPT), ("Coder", T.CODER_PROMPT), ("Tester", T.TESTER_PROMPT)]}


def render(rec: dict) -> str:
    out = [f"task={rec['task']} solved={rec['solved']} status={rec['status']} rounds={rec['rounds']} "
           f"tokens={rec['prompt_tokens'] + rec['completion_tokens']}", f"handoffs: {rec['handoffs']}",
           f"shell_log: {rec['shell_log']}", "node log:"]
    out += [f"  {e}" for e in rec["log"]]
    out.append("\n================ model calls ================")
    for i, c in enumerate(rec["calls"], 1):
        who = NAMES.get(c["role"], c["role"])
        kind = "tool result" if c["input"]["role"] == "tool" else f"{c['input']['role']} message"
        out.append(f"\n--- call {i} ({who}) receives {kind}:\n{c['input']['content']}")
        for tc in c["reply"]["tool_calls"]:
            out.append(f">>> call {i} ({who}) calls {tc['name']} {tc['arguments']}")
        if c["reply"]["content"]:
            out.append(f">>> call {i} ({who}) replies [{c['reply']['finish_reason']}]:\n{c['reply']['content']}")
    out.append("\n================ final reports ================")
    for k, v in rec["reports"].items():
        out.append(f"[{k}]\n{v}\n")
    return "\n".join(out)


def main() -> int:
    dest = ROOT / "audit_views"
    dest.mkdir(exist_ok=True)
    with open(ROOT / "artifacts" / "mast_audit.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            name = row["job_id"].replace("/", "__")
            src = ROOT / "artifacts" / "transcripts" / f"{name}.json"
            (dest / f"{name}.txt").write_text(render(json.loads(src.read_text())), encoding="utf-8")
            print("wrote", dest / f"{name}.txt")
    return 0


if __name__ == "__main__":
    sys.exit(main())
