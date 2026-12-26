"""Hermes hooks -> Sentry Agent Tracing spans (invoke_agent > chat / execute_tool).

Nothing here changes what the agent does unless BURN_ARM=after, which turns on the pre-filter.
Hooks can fire on different threads, so parents are passed explicitly, never via the active span.
"""
from __future__ import annotations
import json, os, re, sys, threading, time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.append(os.environ.get("BURN_VENDOR", str(ROOT / "vendor")))
import sentry_sdk
from sentry_sdk import traces

from . import prefilter
from .diagnose import answer_of, grade, problems, tool_specs

AGENT = "hermes-vault"
ARM = os.environ.get("BURN_ARM", "before")
MAX = 8000
ROUTE = {}  # set by the router: extra attributes for the next agent span, e.g. {"burn.route": "cloud"}
_lock = threading.RLock()
_turns: dict[str, "Turn"] = {}
_aux: dict[str, object] = {}


class Turn:
    def __init__(self, span, common):
        self.span, self.common = span, common
        self.chats, self.tools, self.specs, self.seen = {}, {}, {}, set()
        self.count = {"model_calls": 0, "tool_calls": 0, "tool_errors": 0, "input_tokens": 0,
                      "output_tokens": 0, "problems": 0, "wasted_tokens": 0}
        self.labels, self.final = [], ""


def _js(v) -> str:
    return (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str))[:MAX]


def _log(kind, **row):
    if path := os.environ.get("BURN_LOG"):
        with _lock, open(path, "a") as f:
            f.write(json.dumps({"t": time.time(), "kind": kind, "run": os.environ.get("BURN_RUN", ""), "arm": ARM, **row}, default=str) + "\n")


def _parts(m) -> dict:
    parts = [{"type": "text", "content": str(m["content"])}] if m.get("content") else []
    for tc in m.get("tool_calls") or []:
        fn = tc.get("function", {})
        parts.append({"type": "tool_call", "id": tc.get("id"), "name": fn.get("name"), "arguments": fn.get("arguments")})
    if m.get("role") == "tool":
        parts = [{"type": "tool_call_response", "id": m.get("tool_call_id"), "content": str(m.get("content"))}]
    return {"role": m.get("role"), "parts": parts}


def _span(op, name, turn, extra):
    return traces.start_span(name=name, parent_span=turn.span, active=False,
                             attributes={**turn.common, "sentry.op": f"gen_ai.{op}", "gen_ai.operation.name": op, **extra})


def _fail(span, kind, message=""):
    span.status = "error"
    span.set_attribute("error.type", kind)
    if message:
        span.set_attribute("sentry.status.message", str(message)[:500])


def on_turn_start(session_id="", turn_id="", user_message="", model="", **_):
    sid = re.sub(r"[^\w-]", "-", session_id or turn_id or "session")
    common = {"gen_ai.agent.name": AGENT, "gen_ai.conversation.id": sid, "gen_ai.request.model": model,
              "burn.arm": ARM, "burn.run": os.environ.get("BURN_RUN", ""), "burn.question": os.environ.get("BURN_Q", ""), **ROUTE}
    traces.new_trace()
    span = traces.start_span(name=f"invoke_agent {AGENT}", parent_span=None, active=False, attributes={
        **common, "sentry.op": "gen_ai.invoke_agent", "gen_ai.operation.name": "invoke_agent",
        "gen_ai.input.messages": _js([{"role": "user", "parts": [{"type": "text", "content": str(user_message)}]}])})
    turn = Turn(span, common)
    with _lock:
        _turns[session_id] = turn
    if ARM == "before" or ROUTE.get("burn.route") == "cloud" or not os.environ.get("BURN_VAULT"):
        return None
    s = traces.start_span(name="vault.prefilter bm25+links", parent_span=span, active=False,
                          attributes={**common, "sentry.op": "function"})
    hits = prefilter.retrieve(Path(os.environ["BURN_VAULT"]), str(user_message))
    s.set_attribute("burn.prefilter.notes", json.dumps([[n, sc] for n, sc, _ in hits]))
    cover = prefilter.coverage(str(user_message), hits)
    s.set_attribute("burn.prefilter.coverage", cover)
    s.end()
    _log("prefilter", notes=[n for n, _, _ in hits], coverage=cover)
    question = str(user_message).strip().split("\n\n")[0] if ARM == "routed" else ""
    return {"context": prefilter.context(hits, question=question)} if hits else None


def on_model_start(session_id="", api_request_id="", model="", provider="", request=None, request_messages=None,
                   api_call_count=0, retry_count=0, **_):
    turn = _turns.get(session_id)
    if not turn:
        return
    turn.specs = tool_specs(request) or turn.specs
    msgs = [m for m in request_messages or [] if isinstance(m, dict)]
    span = _span("chat", f"chat {model}", turn, {
        "gen_ai.provider.name": provider or "custom", "gen_ai.request.model": model,
        "gen_ai.input.messages": _js([_parts(m) for m in msgs if m.get("role") != "system"][-4:]),
        "burn.api_call": api_call_count, "burn.retry_count": retry_count, "burn.context_messages": len(msgs)})  # not started_at: Hermes keeps the first attempt's time on retries
    turn.chats[api_request_id] = span


def on_model_end(session_id="", api_request_id="", usage=None, assistant_message=None, finish_reason="",
                 response_model=None, api_duration=0, started_at=None, first_chunk_at=None, **_):
    turn = _turns.get(session_id)
    span = turn and turn.chats.pop(api_request_id, None)
    if not span:
        return
    u = usage or {}
    total_in, out = int(u.get("prompt_tokens") or u.get("input_tokens") or 0), int(u.get("output_tokens") or 0)
    calls, content = getattr(assistant_message, "tool_calls", None) or [], getattr(assistant_message, "content", None)
    found = problems(calls, content, turn.specs, turn.seen)
    msg = {"role": "assistant", "content": content, "tool_calls": [
        {"id": tc.id, "function": {"name": tc.function.name, "arguments": tc.function.arguments}} for tc in calls]}
    span.set_attributes({
        "gen_ai.response.model": response_model or turn.common["gen_ai.request.model"],
        "gen_ai.response.finish_reasons": json.dumps([finish_reason]),
        "gen_ai.output.messages": _js([_parts(msg)]),
        "gen_ai.usage.input_tokens": total_in, "gen_ai.usage.output_tokens": out, "gen_ai.usage.total_tokens": total_in + out,
        "gen_ai.usage.cache_read.input_tokens": int(u.get("cache_read_tokens") or 0),
        "burn.problems": json.dumps(found), "burn.problem_count": len(found)})
    if first_chunk_at and started_at:
        span.set_attribute("gen_ai.response.time_to_first_chunk", first_chunk_at - started_at)
    c = turn.count
    c["model_calls"] += 1
    c["input_tokens"] += total_in
    c["output_tokens"] += out
    if found:
        c["problems"] += len(found)
        c["wasted_tokens"] += total_in + out
        turn.labels += found
        _fail(span, found[0], ", ".join(found))
    turn.final = content or turn.final
    span.end()
    _log("chat", seconds=api_duration, input_tokens=total_in, output_tokens=out, problems=found, finish=finish_reason,
         calls=[[tc.function.name, tc.function.arguments] for tc in calls], content=(content or "")[:2000])


def on_model_error(session_id="", api_request_id="", error=None, status_code=None, retryable=None, **_):
    turn = _turns.get(session_id)
    span = turn and turn.chats.pop(api_request_id, None)
    if not span:
        return
    err = error or {}
    turn.count["problems"] += 1
    turn.labels.append("api_error")
    span.set_attributes({"http.response.status_code": status_code or 0, "burn.retryable": bool(retryable)})
    _fail(span, str(err.get("type") or "api_error"), err.get("message", ""))
    span.end()
    _log("api_error", status=status_code, error=err)


def on_tool_start(session_id="", tool_name="", args=None, tool_call_id="", **_):
    if turn := _turns.get(session_id):
        turn.tools[tool_call_id] = _span("execute_tool", f"execute_tool {tool_name}", turn, {
            "gen_ai.tool.name": tool_name, "gen_ai.tool.call.arguments": _js(args or {})})


def on_tool_end(session_id="", tool_name="", args=None, tool_call_id="", result=None, status=None,
                error_type=None, error_message=None, duration_ms=0, **_):
    turn = _turns.get(session_id)
    if not turn:
        return
    if tool_call_id not in turn.tools:  # rejected before execution, so on_tool_start never fired
        on_tool_start(session_id, tool_name, args, tool_call_id)
    span = turn.tools.pop(tool_call_id)
    span.set_attribute("gen_ai.tool.call.result", _js(result if result is not None else ""))
    turn.count["tool_calls"] += 1
    failed = bool(status) and status not in ("ok", "success")
    if failed:
        turn.count["tool_errors"] += 1
        _fail(span, error_type or status, error_message or "")
    span.end()
    _log("tool", name=tool_name, args=args, status=status, error=error_message, ms=duration_ms, result_chars=len(str(result)))


def on_aux_start(session_id="", api_request_id="", aux_task="", model="", provider="", **_):
    if turn := _turns.get(session_id):
        _aux[api_request_id] = _span("chat", f"chat {model}", turn, {
            "gen_ai.provider.name": provider or "custom", "gen_ai.request.model": model, "burn.aux_task": aux_task})


def on_aux_end(api_request_id="", usage=None, aux_task="", **_):
    if span := _aux.pop(api_request_id, None):
        u = usage or {}
        i, o = int(u.get("prompt_tokens") or 0), int(u.get("output_tokens") or 0)
        span.set_attributes({"gen_ai.usage.input_tokens": i, "gen_ai.usage.output_tokens": o, "gen_ai.usage.total_tokens": i + o})
        span.end()
        _log("aux", task=aux_task, input_tokens=i, output_tokens=o)


def on_turn_end(session_id="", completed=None, failed=None, interrupted=None, turn_exit_reason="", **_):
    with _lock:
        turn = _turns.pop(session_id, None)
    if not turn:
        return
    for span in [*turn.chats.values(), *turn.tools.values()]:
        _fail(span, "abandoned")
        span.end()
    turn.span.set_attributes({f"burn.{k}": v for k, v in turn.count.items()})
    turn.span.set_attributes({
        "burn.exit": str(turn_exit_reason), "burn.problems": json.dumps(turn.labels),
        "gen_ai.output.messages": _js([{"role": "assistant", "parts": [{"type": "text", "content": turn.final}]}])})
    if expect := os.environ.get("BURN_EXPECT"):  # benchmark only: known answer, so wrong-but-green traces can be filtered
        turn.span.set_attribute("burn.correct", grade(json.loads(expect), turn.final))
    if failed or completed is False:
        _fail(turn.span, "turn_failed", turn_exit_reason)
    trace_id = turn.span.trace_id
    turn.span.end()
    sentry_sdk.flush(timeout=20)
    _log("turn", trace_id=trace_id, completed=completed, failed=failed, exit=turn_exit_reason, labels=turn.labels,
         final=turn.final, route=dict(ROUTE), **turn.count)


def on_time_limit(*_):
    """The benchmark's time limit: close open traces as failures so slow runs are not lost."""
    for sid in list(_turns):
        on_turn_end(sid, completed=False, failed=True, turn_exit_reason="time_limit")
    os._exit(124)


def _scrub(span, hint):
    span.get("attributes", {}).pop("process.command_args", None)  # local paths
    return span


def init_sentry(dsn, **extra):
    sentry_sdk.init(
        dsn=dsn, traces_sample_rate=1.0, environment="bench", release="burn-detective@0.1.0", before_send_span=_scrub,
        server_name="laptop",  # keep the real hostname out of public screenshots
        # Hermes talks to every provider through the OpenAI SDK; auto-instrumentation would double count tokens.
        default_integrations=False, auto_enabling_integrations=False, **extra)


def register(ctx) -> None:
    init_sentry(os.environ.get("SENTRY_DSN") or None)
    for hook, fn in {"pre_llm_call": on_turn_start, "pre_api_request": on_model_start, "post_api_request": on_model_end,
                     "api_request_error": on_model_error, "on_tool_start": on_tool_start, "post_tool_call": on_tool_end,
                     "pre_auxiliary_call": on_aux_start, "post_auxiliary_call": on_aux_end, "on_session_end": on_turn_end}.items():
        ctx.register_hook(hook, fn)
