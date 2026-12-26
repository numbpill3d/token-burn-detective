"""One in-process turn of the real Hermes AIAgent (no gateway). Reads its job as JSON on stdin."""
import json, os, signal, sys
from pathlib import Path
sys.path.insert(0, os.environ["HERMES_SRC"])
job = json.load(sys.stdin)
from hermes_cli.plugins import discover_plugins
discover_plugins()
burn = sys.modules["hermes_plugins.burn_detective"]
# Set here because Hermes loads plugins on a worker thread, where signal handlers are not allowed.
signal.signal(signal.SIGTERM, burn.on_time_limit)
from run_agent import AIAgent

SCHEMA = {"type": "json_schema", "json_schema": {"name": "vault_answer", "strict": True, "schema": {
    "type": "object", "additionalProperties": False, "required": ["found", "answer"],
    "properties": {"found": {"type": "boolean", "description": "true only if the notes contain the answer"},
                   "answer": {"type": "string"}}}}}


def turn(cfg, key, toolsets):
    agent = AIAgent(base_url=cfg["base_url"], api_key=key or "ollama", provider="custom", model=cfg["model"],
                    enabled_toolsets=toolsets, max_iterations=12, quiet_mode=True, skip_context_files=True, skip_memory=True,
                    skip_background_review=True, platform="cli", cwd=job["cwd"], session_id=job["session_id"],
                    request_overrides=cfg.get("overrides"))
    if "11434" not in cfg["base_url"]:
        agent._ollama_num_ctx = None  # Hermes would send this Ollama-only option to the cloud host, which rejects it
    r = agent.run_conversation(job["prompt"])
    # Hermes skips its end-of-turn hook when the provider call fails for good; close the trace anyway.
    for sid in list(burn._turns):
        burn.on_turn_end(sid, completed=False, failed=True, turn_exit_reason=str(r.get("error") or "provider_error")[:200])
    return r


if fallback := job.get("fallback"):
    # Whether to trust the local model is decided by code, never by the model's own say-so.
    hits = burn.prefilter.retrieve(Path(os.environ["BURN_VAULT"]), job["prompt"])
    reason = "" if burn.prefilter.coverage(job["prompt"], hits) >= 0.45 else "low_coverage"
    if not reason:
        burn.ROUTE.update({"burn.route": "local"})
        r = turn({**job, "overrides": {"response_format": SCHEMA}}, "", [])
        final = r.get("final_response") or ""
        if not burn.answer_of(final):
            reason = "model_said_not_found"
        elif not burn.prefilter.grounded(burn.answer_of(final), job["prompt"], hits):
            reason = "answer_not_grounded"
    if reason:
        print("@@FALLBACK", reason)
        burn.ROUTE.update({"burn.route": "cloud", "burn.fallback_reason": reason})
        r = turn(fallback, os.environ.get("BURN_FALLBACK_KEY"), ["file"])
else:
    r = turn(job, os.environ.get("BURN_KEY"), ["file"])
print("\n@@RESULT " + json.dumps({k: r.get(k) for k in ("final_response", "completed", "partial", "error", "api_calls", "turn_exit_reason")}, default=str))
