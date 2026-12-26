"""Run one benchmark question through real Hermes.  usage: run.py ARM QID [--cloud] [--timeout S]"""
import argparse, json, os, re, subprocess, sys, tempfile, time, uuid
from pathlib import Path
import make_vault
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "profile/plugins/burn_detective"))
from diagnose import grade
ROOT = Path(__file__).resolve().parents[1]
HERMES = Path(os.environ.get("HERMES_SRC", "~/.hermes/hermes-agent")).expanduser()
# The Python environment Hermes installed for itself; override with HERMES_PY.
PY = os.environ.get("HERMES_PY") or max(Path("~/.hermes/installs").expanduser().glob("*/environments/*/venv/bin/python"), key=lambda p: p.parent.stat().st_mtime, default=sys.executable)
GROQ = "HERMES_CUSTOM_API_GROQ_COM_OPENAI_V1_EF796606_API_KEY"
PROMPT = "{q}\n\nThe answer is in the markdown notes in the current folder. Finish with one line starting with ANSWER:"


def env_value(path, key):
    p = Path(path).expanduser()
    for line in p.read_text().splitlines() if p.exists() else []:
        if line.startswith(key + "="):
            return line.split("=", 1)[1].strip().strip("'\"")
    return ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("arm", choices=["before", "after", "routed"]); ap.add_argument("qid")
    ap.add_argument("--cloud", action="store_true"); ap.add_argument("--model")
    ap.add_argument("--timeout", type=int, default=900); ap.add_argument("--log", default=str(ROOT / "results/runs.jsonl"))
    a = ap.parse_args()
    q = next(x for x in json.loads((ROOT / "bench/questions.json").read_text()) + json.loads((ROOT / "bench/questions_fallback.json").read_text()) if x["id"] == a.qid)
    a.log = str(Path(a.log).resolve())
    run = uuid.uuid4().hex[:8]
    # num_ctx is an Ollama extension; hosted endpoints reject it. 64K is the smallest window Hermes accepts.
    cfg = (ROOT / "bench/config.base.yaml").read_text()
    (ROOT / "profile/config.yaml").write_text(cfg if a.cloud else cfg.replace("model:\n", "model:\n  ollama_num_ctx: 65536\n", 1))
    with tempfile.TemporaryDirectory(prefix="vault-") as d:
        make_vault.main(Path(d))
        env = {**os.environ, "BURN_ARM": a.arm, "BURN_RUN": run, "BURN_Q": a.qid, "BURN_EXPECT": json.dumps(q),
               "BURN_VAULT": d, "BURN_LOG": a.log, "SENTRY_DSN": env_value("~/.config/sentry/credentials.env", "SENTRY_DSN")}
        env |= {"HERMES_HOME": str(ROOT / "profile"), "HERMES_SRC": str(HERMES), "TERMINAL_CWD": d, "HERMES_DISABLE_LAZY_INSTALLS": "1"}
        job = {"model": a.model or ("openai/gpt-oss-120b" if a.cloud else "burn-qwen2.5:3b"), "cwd": d, "session_id": f"burn-{a.arm}-{a.qid}-{run}",
               "base_url": "https://api.groq.com/openai/v1" if a.cloud else "http://127.0.0.1:11434/v1", "prompt": PROMPT.format(q=q["q"])}
        if a.cloud:
            job["overrides"] = {"reasoning_effort": "low"}  # Hermes sends "default" to Groq, which gpt-oss rejects with a 400
            env["BURN_KEY"] = env_value("~/.hermes/.env", GROQ)
        if a.arm == "routed":  # local first, cloud only when the local model says the notes lack the answer
            job["fallback"] = {"model": "openai/gpt-oss-120b", "base_url": "https://api.groq.com/openai/v1", "overrides": {"reasoning_effort": "low"}}
            env["BURN_FALLBACK_KEY"] = env_value("~/.hermes/.env", GROQ)
        t = time.time()
        p = subprocess.Popen([str(PY), str(ROOT / "bench/turn.py")], env=env, cwd=d, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            (out, err), code = p.communicate(json.dumps(job), timeout=a.timeout), p.returncode
        except subprocess.TimeoutExpired:
            wall = time.time() - t
            p.terminate()  # the plugin closes the trace and flushes it
            try:
                out, err = p.communicate(timeout=30)
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
            code = "timeout"
        else:
            wall = time.time() - t
    m = re.search(r"@@RESULT (.*)", out)
    final = (json.loads(m[1]).get("final_response") or "") if m else ""
    row = {"kind": "result", "run": run, "arm": a.arm, "q": a.qid, "model": job["model"],
           "wall": round(wall, 1), "fell_back": (re.search(r"@@FALLBACK (\w+)", out) or [0, ""])[1], "exit": code if code == "timeout" else p.returncode, "correct": grade(q, final), "sentry": bool(env["SENTRY_DSN"])}
    with open(a.log, "a") as f:
        f.write(json.dumps(row) + "\n")
    print(json.dumps(row)); print("--- out\n" + out[-900:]); print("--- err\n" + err[-900:])


if __name__ == "__main__":
    main()
