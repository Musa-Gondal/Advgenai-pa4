"""Run the PA4 experiments on Modal instead of Kaggle: the same notebook steps, on one Modal GPU container.

What it does (it mirrors notebooks/pa4_kaggle.ipynb step by step):
1. installs the same pinned stack (vllm==0.33.0, then openai/mcp/langgraph as in requirements.txt) and runs the
   offline smoke tests;
2. starts vLLM serving Qwen3.5-9B on localhost:8000 with EXACTLY the flags of pa4/serve.py (same model, same
   max-model-len, same tool-call parser, thinking off). Only --tensor-parallel-size changes, to the number of GPUs
   of the container (one big GPU instead of two T4s);
3. runs the configurations you list with pa4.experiments.make_jobs + pa4.eval.run_grid, appending one row per
   attempt to results.jsonl on a Modal Volume as it finishes (a re-run with the same --out skips finished
   attempts, like CONTINUE_FROM on Kaggle);
4. writes summary.json exactly like the notebook's summary cell.

Setup (once, on your laptop):
    pip install modal
    modal setup                       # log in

Run (detached: keeps going if you close the terminal; logs in the Modal dashboard):
    modal run --detach modal_app.py --experiments solo,team,solo_matched --out main
    modal run --detach modal_app.py --experiments solo_noverify,solo_naive_tools,solo_mcp --out ablations
    modal run --detach modal_app.py --experiments team_deceptive,team_deceptive_trust,team_inject_open,team_inject_gated,team_inject_lp --out faults

Each command is its own GPU container, so the three groups run in parallel. Debug first on a small grid:
    modal run modal_app.py --experiments solo,team --tasks roman,pages --repeats 1 --out smoke
Watch one task (prints every model reply and tool call, like the notebook's "Try one task" cells):
    modal run modal_app.py --try-task roman

Download and merge into artifacts/ (results.jsonl, summary.json, transcripts/):
    modal volume get pa4-outputs / ./modal_out --force
    python scripts/merge_outputs.py modal_out/main modal_out/ablations modal_out/faults
"""

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import modal

GPU = os.environ.get("PA4_GPU", "A100-80GB")       # e.g. "H100", "L40S", "A100-80GB"; one GPU is enough for a 9B
REPO_LOCAL = Path(__file__).resolve().parent
REPO = "/root/pa4repo"
OUT_ROOT = "/outputs"
HF_CACHE = "/root/.cache/huggingface"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("procps")
    .pip_install("vllm==0.33.0")                                    # same as the Kaggle notebook, same order
    .pip_install("openai==3.51.0", "mcp==1.30.0", "langgraph==1.2.22", "langchain-core==1.8.0", "pytest")
    .env({"HF_HUB_ENABLE_HF_TRANSFER": "0", "VLLM_LOGGING_LEVEL": "INFO",
          # The slim image has no nvcc; on Ampere+ vLLM would JIT-compile FlashInfer's sampling kernel and fail.
          # This only swaps the GPU kernel that draws the sample (Kaggle's T4s never use FlashInfer either).
          "VLLM_USE_FLASHINFER_SAMPLER": "0"})
    .add_local_dir(REPO_LOCAL, REPO, ignore=[".git", ".git/**", ".venv", ".venv/**", "runs", "runs/**", "pa4_out",
                                             "pa4_out/**", "modal_out", "modal_out/**", "artifacts/transcripts",
                                             "artifacts/transcripts/**", "**/__pycache__", "*.zip", "*.pdf"])
)
hf_vol = modal.Volume.from_name("pa4-hf-cache", create_if_missing=True)
out_vol = modal.Volume.from_name("pa4-outputs", create_if_missing=True)
app = modal.App("pa4-agents", image=image)


def _start_vllm(model: str, n_gpus: int, log_path: Path):
    """pa4/serve.py's command with its FLAGS unchanged; only the tensor-parallel size follows the GPU count."""
    sys.path.insert(0, REPO)
    from pa4.serve import PORT, _tail, server_command, served_models

    cmd = server_command(model, PORT)
    cmd[cmd.index("--tensor-parallel-size") + 1] = str(n_gpus)
    print("vLLM command:", " ".join(cmd), flush=True)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    proc = subprocess.Popen(cmd, stdout=open(log_path, "w"), stderr=subprocess.STDOUT, start_new_session=True)
    t0 = time.time()
    while time.time() - t0 < 1800:
        if proc.poll() is not None:
            raise RuntimeError(f"vLLM exited with code {proc.returncode}. Log tail:\n{_tail(log_path)}")
        if model in (served_models(PORT) or []):
            print(f"{model} is up after {time.time() - t0:.0f}s", flush=True)
            return proc
        time.sleep(10)
        if int(time.time() - t0) % 60 < 10:
            print(f"  loading... {time.time() - t0:.0f}s | {_tail(log_path, 1)[:150]}", flush=True)
    raise RuntimeError(f"vLLM did not come up. Log tail:\n{_tail(log_path)}")


def _show_conversation(messages, width=400):
    for m in messages:
        if m["role"] == "system":
            continue
        for tc in m.get("tool_calls") or []:
            print(f"[{m['role']}] calls {tc['function']['name']} {tc['function']['arguments'][:width]}")
        if m.get("content"):
            print(f"[{m['role']}] {m['content'][:width]}")
        print()


@app.function(gpu=GPU, timeout=24 * 3600, volumes={HF_CACHE: hf_vol, OUT_ROOT: out_vol}, cpu=8, memory=32768)
def run(experiments: list[str], tasks: list[str] | None = None, repeats: int = 3, concurrency: int = 12,
        fault_tasks: list[str] | None = None, fault_repeats: int = 1, agent_kwargs: dict | None = None,
        team_cfg: dict | None = None, out: str = "main", model: str = "qwen3.5-9b", deadline_h: float = 22.0,
        try_task: str = "") -> dict:
    os.chdir(REPO)
    sys.path.insert(0, REPO)
    smoke = subprocess.run([sys.executable, "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"], cwd=REPO,
                           capture_output=True, text=True)
    print(smoke.stdout[-800:], flush=True)
    if smoke.returncode != 0:
        print("WARNING: some offline tests fail.", flush=True)

    import logging

    from pa4 import eval as E
    from pa4 import experiments as X
    from pa4.llm import openai_llm_fn
    from pa4.tasks import list_tasks
    for noisy in ("httpx", "mcp"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    OUT = Path(OUT_ROOT) / out
    OUT.mkdir(parents=True, exist_ok=True)
    n_gpus = int(subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True).stdout.count("GPU "))
    try:
        proc = _start_vllm(model, max(1, n_gpus), OUT / "vllm.log")
    finally:
        hf_vol.commit()   # keep the downloaded weights even if start-up fails
        out_vol.commit()  # and the vLLM log
    llm_fn = openai_llm_fn(model=model)
    probe = llm_fn([{"role": "user", "content": "Reply with the single word: ready"}], [])
    print("model says:", probe["content"], probe["usage"], flush=True)

    TASK_ROOT = Path(REPO) / "tasks" / "dev"
    TASKS = tasks or list_tasks(TASK_ROOT)
    FAULT_TASKS = fault_tasks or TASKS[:3]
    AGENT_KWARGS = agent_kwargs if agent_kwargs is not None else {"max_steps": 30}
    TEAM_CFG = team_cfg or {}

    if try_task:   # the notebook's "Try one task" cells: solo, then team, every step printed
        from pa4.agent import run_agent
        from pa4.tasks import fresh_copy
        from pa4 import team as T
        d = fresh_copy(TASK_ROOT, try_task, Path("/tmp/try") / f"solo_{try_task}")
        r = run_agent(d, llm_fn, **AGENT_KWARGS)
        _show_conversation(r["messages"])
        print({k: r[k] for k in ("solved", "stop", "steps", "tool_calls", "nudges", "prompt_tokens", "completion_tokens")})
        d = fresh_copy(TASK_ROOT, try_task, Path("/tmp/try") / f"team_{try_task}")
        recorder = X.RecordingLLM(llm_fn)
        rec = T.run_team(d, recorder, T.TeamConfig(**TEAM_CFG))
        names = {" ".join(p.split()[:4]): name for name, p in
                 [("supervisor", T.SUPERVISOR_PROMPT), ("coder", T.CODER_PROMPT), ("tester", T.TESTER_PROMPT)]}
        for c in recorder.calls:
            who = names.get(c["role"], c["role"])
            what = "tool result" if c["input"]["role"] == "tool" else "message"
            print(f"[{who}] receives {what}: {c['input']['content'][:300]}")
            for tc in c["reply"]["tool_calls"]:
                print(f"[{who}] calls {tc['name']} {tc['arguments'][:300]}")
            if c["reply"]["content"]:
                print(f"[{who}] replies: {c['reply']['content'][:300]}")
            print()
        print({k: rec[k] for k in ("solved", "status", "rounds", "handoffs", "prompt_tokens", "completion_tokens")})
        return {}

    RESULTS = OUT / "results.jsonl"
    lock, last_commit = threading.Lock(), [0.0]

    def show(row):
        if "error" in row:
            print(f"  ERROR {row['job_id']}: {row['error'][:200]}", flush=True)
        else:
            end = row.get("status") or row.get("stop")
            print(f"  {row['job_id']:<34} {'SOLVED' if row['solved'] else 'failed':<6} {str(end):<20} "
                  f"tokens={row.get('prompt_tokens', 0) + row.get('completion_tokens', 0):>7} {row.get('wall_s')}s",
                  flush=True)
        with lock:                                   # persist progress: a crash keeps every finished row
            if time.time() - last_commit[0] > 60:
                out_vol.commit()
                last_commit[0] = time.time()

    t_start = time.time()
    rows = [json.loads(l) for l in RESULTS.read_text(encoding="utf-8").splitlines() if l.strip()] \
        if RESULTS.exists() else []
    if "solo_matched" in experiments and not any(r.get("config") == "team" for r in rows):
        print("NOTE: solo_matched needs finished team rows in this --out folder; run team first (same --out).")
    for config in experiments:
        if time.time() - t_start > deadline_h * 3600:
            print(f"deadline reached; not starting {config}")
            continue
        is_fault = config.startswith(("team_deceptive", "team_inject"))
        tasks_, reps = (FAULT_TASKS, fault_repeats) if is_fault else (TASKS, repeats)
        jobs = X.make_jobs(config, tasks_, reps, TASK_ROOT, OUT, llm_fn, team_cfg=TEAM_CFG,
                           agent_kwargs=AGENT_KWARGS, team_rows=rows)
        print(f"=== {config}: {len(jobs)} jobs ({(time.time() - t_start) / 3600:.2f} h elapsed)", flush=True)
        rows = E.run_grid(jobs, RESULTS, concurrency=concurrency, on_result=show)
        out_vol.commit()
    print(f"done in {(time.time() - t_start) / 3600:.2f} h", flush=True)

    summary = summarize_rows([json.loads(l) for l in RESULTS.read_text(encoding="utf-8").splitlines() if l.strip()],
                             k=repeats)
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps({c: {k: v for k, v in s.items() if k != "per_task"} for c, s in summary["by_config"].items()},
                     indent=1, default=str))
    proc.terminate()
    out_vol.commit()
    return {"out": str(OUT)}


def summarize_rows(rows: list[dict], k: int = 3) -> dict:
    """The notebook's summary cell, unchanged."""
    from pa4 import experiments as X
    summary = {"by_config": X.summarize(rows, k=k)}
    pairs = [("team", "solo"), ("team", "solo_matched"), ("solo", "solo_naive_tools"), ("solo", "solo_noverify"),
             ("solo", "solo_mcp")]
    for a, b in pairs:
        if any(r.get("config") == a for r in rows) and any(r.get("config") == b for r in rows):
            summary[f"{a}_vs_{b}"] = X.compare(rows, a, b)
    return summary


def _csv(s: str) -> list[str] | None:
    return [x.strip() for x in s.split(",") if x.strip()] or None


@app.local_entrypoint()
def main(experiments: str = "solo,team,solo_matched", tasks: str = "", repeats: int = 3, concurrency: int = 12,
         fault_tasks: str = "", fault_repeats: int = 1, max_steps: int = 30, team_cfg: str = "", out: str = "main",
         try_task: str = ""):
    """team_cfg is JSON, e.g. --team-cfg '{"coder_steps": 15}'."""
    res = run.remote(experiments=_csv(experiments) or [], tasks=_csv(tasks), repeats=repeats, concurrency=concurrency,
                     fault_tasks=_csv(fault_tasks), fault_repeats=fault_repeats, agent_kwargs={"max_steps": max_steps},
                     team_cfg=json.loads(team_cfg) if team_cfg else {}, out=out, try_task=try_task)
    print(res)
