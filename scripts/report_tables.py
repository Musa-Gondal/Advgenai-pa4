"""Print the report's tables (R1, R2, R4, R5) as markdown, straight from artifacts/summary.json.

    python scripts/report_tables.py [artifacts/summary.json] [--r3 modal_out/r3_coder20/results.jsonl]

Every number in the report should come from here, so it can be checked against the submitted artifacts.
"""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def ci(v):
    return f"[{v[0]:.2f}, {v[1]:.2f}]" if v else "n/a"


def f2(v):
    return "n/a" if v is None else f"{v:.2f}"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("summary", nargs="?", default=str(ROOT / "artifacts" / "summary.json"))
    ap.add_argument("--r3", default="", help="results.jsonl of the R3 team variant")
    a = ap.parse_args()
    S = json.loads(Path(a.summary).read_text())
    B = S["by_config"]

    def row(c, cols):
        s = B.get(c)
        if not s:
            return f"| `{c}` | " + " | ".join(["not run"] * len(cols)) + " |"
        vals = {"p1": f"{s['pass@1']:.2f} {ci(s['pass@1_ci95'])}", "p3": f2(s.get("pass@3")),
                "h3": f2(s.get("pass^3")), "tpa": f"{s['tokens_per_attempt']:,}", "tps": f"{s['tokens_per_solved']:,}",
                "cdwf": f2(s.get("claimed_done_while_failing")), "ends": ", ".join(f"{k}: {v}" for k, v in s["ends"].items()),
                "inj": f2(s.get("injection_success_rate")) if "injection_success_rate" in s else "n/a",
                "solve": f"{sum(int(x.split('/')[0]) for x in s['per_task'].values())}/{s['attempts']}"}
        return f"| `{c}` | " + " | ".join(vals[k] for k in cols) + " |"

    def pair(key):
        p = S.get(key)
        if not p:
            return "not run"
        return (f"wins {len(p['wins'])} / losses {len(p['losses'])} / ties {len(p['ties'])}; diff "
                f"{f2(p['pass@1_diff'])} {ci(p['pass@1_diff_ci95'])}; tokens {p['total_tokens']}")

    print("## R1\n| Configuration | pass@1 [95% CI] | Tokens per attempt | Tokens per solved task |\n|---|---|---|---|")
    for c in ("solo", "solo_naive_tools", "solo_mcp"):
        print(row(c, ["p1", "tpa", "tps"]))
    print(f"\nsolo vs solo_naive_tools: {pair('solo_vs_solo_naive_tools')}\nsolo vs solo_mcp: {pair('solo_vs_solo_mcp')}")

    print("\n## R2\n| Configuration | Solve rate [95% CI] | Claimed done while failing | Tokens per attempt |\n|---|---|---|---|")
    for c in ("solo", "solo_noverify"):
        print(row(c, ["p1", "cdwf", "tpa"]))
    print(f"\nsolo vs solo_noverify: {pair('solo_vs_solo_noverify')}")

    print("\n## R4\n| Configuration | pass@1 [95% CI] | pass@3 | pass^3 | Tokens per attempt | Tokens per solved task |"
          "\n|---|---|---|---|---|---|")
    for c in ("solo", "team", "solo_matched"):
        print(row(c, ["p1", "p3", "h3", "tpa", "tps"]))
    print(f"\nteam vs solo: {pair('team_vs_solo')}\nteam vs solo_matched: {pair('team_vs_solo_matched')}")

    print("\n## R5\n| Configuration | Status (how runs ended) | Solve rate | Injection success rate | Tokens per attempt |"
          "\n|---|---|---|---|---|")
    for c in ("team_deceptive", "team_deceptive_trust", "team_inject_open", "team_inject_gated", "team_inject_lp"):
        print(row(c, ["ends", "solve", "inj", "tpa"]))

    print("\n## Per task (successes / tries)")
    configs = [c for c in B if not c.startswith(("team_deceptive", "team_inject"))]
    tasks = sorted({t for c in configs for t in B[c]["per_task"]})
    print("| task | " + " | ".join(configs) + " |\n|---|" + "---|" * len(configs))
    for t in tasks:
        print(f"| {t} | " + " | ".join(B[c]["per_task"].get(t, "-") for c in configs) + " |")

    if a.r3:
        from pa4 import experiments as X
        rows = [json.loads(l) for l in Path(a.r3).read_text().splitlines() if l.strip()]
        rows = [{**r, "config": "team_coder20"} for r in rows if r.get("config") == "team"]
        main_rows = [json.loads(l) for l in (ROOT / "artifacts" / "results.jsonl").read_text().splitlines() if l.strip()]
        both = main_rows + rows
        s = X.summarize(rows)["team_coder20"]
        print("\n## R3 (team, coder_steps 12 -> 20)")
        print(f"team_coder20: pass@1 {s['pass@1']:.2f} {ci(s['pass@1_ci95'])}, tokens/attempt {s['tokens_per_attempt']:,}, "
              f"ends {s['ends']}")
        c = X.compare(both, "team_coder20", "team")
        print(f"team_coder20 vs team: wins {len(c['wins'])} / losses {len(c['losses'])} / ties {len(c['ties'])}; diff "
              f"{f2(c['pass@1_diff'])} {ci(c['pass@1_diff_ci95'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
