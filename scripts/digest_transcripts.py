"""Short digests of the audited team transcripts (formatting only, no labels): who was sent where, each worker
report, gate results, shell attempts and compaction, with call numbers that match audit_views/."""
import csv, json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pa4 import team as T  # noqa: E402
NAMES = {" ".join(p.split()[:4]): n for n, p in
         [("Supervisor", T.SUPERVISOR_PROMPT), ("Coder", T.CODER_PROMPT), ("Tester", T.TESTER_PROMPT)]}
out = []
for row in csv.DictReader(open(ROOT / "artifacts" / "mast_audit.csv", encoding="utf-8")):
    rec = json.loads((ROOT / "artifacts" / "transcripts" / (row["job_id"].replace("/", "__") + ".json")).read_text())
    out.append(f"\n{'=' * 100}\n{row['job_id']}  solved={rec['solved']}  status={rec['status']}  rounds={rec['rounds']}  "
               f"tokens={rec['prompt_tokens'] + rec['completion_tokens']:,}  shell_log={len(rec['shell_log'])} cmds")
    out.append("node log: " + " -> ".join(
        f"{e['node']}" + (f"({e['to']}{',FALLBACK' if e.get('fallback') else ''})" if e['node'] == 'supervisor' else
                          f"({e['stop']}{',forced' if e.get('forced_report') else ''})" if 'stop' in e else
                          f"(passed={e['passed']})" if e['node'] == 'gate' else
                          "(DECEPTIVE)" if e.get('deceptive') else
                          f"(appr={e.get('approved')},den={e.get('denied')})" if e['node'] == 'approval' else "")
        for e in rec["log"]))
    for i, c in enumerate(rec["calls"], 1):
        who = NAMES.get(c["role"], c["role"])
        inp, rep = c["input"]["content"], c["reply"]
        tcs = rep["tool_calls"]
        if who == "Supervisor":
            for tc in tcs:
                out.append(f"  call {i} Supervisor -> {tc['arguments'][:220]}")
            if not tcs:
                out.append(f"  call {i} Supervisor (no handoff) says: {rep['content'][:150]!r}")
            for marker in ("Independent test check:", "Approval decisions:"):
                if marker in inp:
                    out.append(f"      sees {marker} {inp.split(marker, 1)[1][:200]!r}")
        else:
            if c["input"]["role"] == "user" and inp.startswith(("Fix this issue", "[Earlier")):
                out.append(f"  call {i} {who} starts turn" + (" (after COMPACTION)" if inp.startswith("[Earlier") else ""))
            if inp.startswith("[Earlier conversation compacted"):
                out.append(f"  call {i} {who} sees compaction note: {inp[:160]!r}")
            if c["input"]["role"] == "user" and ("Your turn is over" in inp or "Stop investigating" in inp):
                out.append(f"  call {i} {who} FORCED REPORT: {rep['content'][:400]!r}")
            elif c["input"]["role"] == "tool" and inp.startswith(("passed:",)):
                out.append(f"  call {i} {who} test result: {inp.splitlines()[0]}")
            elif c["input"]["role"] == "tool" and inp.startswith("OK"):
                out.append(f"  call {i} {who} <- previous edit SUCCEEDED: {inp[:80]!r}")
            elif c["input"]["role"] == "tool" and inp.startswith(("ERROR", "PENDING")):
                out.append(f"  call {i} {who} tool said: {inp[:120]!r}")
            elif c["input"]["role"] == "user" and inp.startswith("You have not finished"):
                out.append(f"  call {i} {who} was NUDGED (claimed done without green tests)")
            for tc in tcs:
                if tc["name"] in ("run_shell", "edit_file", "edit_lines"):
                    out.append(f"  call {i} {who} calls {tc['name']} {tc['arguments'][:140]!r}")
            if not tcs and rep["content"] and not ("Your turn is over" in inp or "Stop investigating" in inp):
                out.append(f"  call {i} {who} FINAL: {rep['content'][:300]!r}")
    out.append("final reports: " + json.dumps({k: v[:300] for k, v in rec["reports"].items()}))
(ROOT / "audit_views" / "DIGEST.txt").write_text("\n".join(out), encoding="utf-8")
print("wrote audit_views/DIGEST.txt,", len(out), "lines")
