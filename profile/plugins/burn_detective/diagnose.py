"""Classify what a model did wrong in one response. Pure functions, no I/O."""
from __future__ import annotations
import json, re, unicodedata

LEAKED = re.compile(r'<tool_call>|<function=|\{\s*"(?:name|function)"\s*:\s*"[\w.-]+"\s*,\s*"(?:arguments|parameters)"')


def tool_specs(request: dict | None) -> dict[str, set[str]]:
    """{tool name: required args} from the provider payload Hermes hands to hooks."""
    body = (request or {}).get("body", request) or {}
    specs = {}
    for t in body.get("tools") or [] if isinstance(body, dict) else []:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        if isinstance(fn, dict) and fn.get("name"):
            params = fn.get("parameters")
            specs[fn["name"]] = set((params if isinstance(params, dict) else {}).get("required") or [])
    return specs


def problems(tool_calls, content: str | None, specs: dict[str, set[str]], seen: set) -> list[str]:
    """Problem labels for one response. `seen` holds this turn's earlier (name, args) pairs."""
    out = []
    if not tool_calls and content and LEAKED.search(content):
        out.append("tool_call_leaked_as_text")
    for tc in tool_calls or []:
        name, raw = tc.function.name, tc.function.arguments
        if getattr(tc.function, "args_repaired", False):
            out.append("malformed_json_repaired")
        if specs and name not in specs:
            out.append("unknown_tool")
        try:
            args = json.loads(raw) if isinstance(raw, str) and raw.strip() else (raw or {})
        except json.JSONDecodeError:
            out.append("malformed_json")
            continue
        if not isinstance(args, dict):
            out.append("args_not_object")
            continue
        if specs.get(name, set()) - set(args):
            out.append("missing_required_arg")
        key = (name, json.dumps(args, sort_keys=True))
        if key in seen:
            out.append("repeated_call")
        seen.add(key)
    return out


def answer_of(text: str | None) -> str:
    """The final answer: a structured {"answer": ...} reply, or the last ANSWER: line."""
    text = unicodedata.normalize("NFKC", text or "").translate(dict.fromkeys(range(0x2010, 0x2016), "-")).strip()
    try:
        d = json.loads(text)
        return str(d.get("answer") or "") if isinstance(d, dict) and d.get("found") else ""
    except json.JSONDecodeError:
        lines = re.findall(r"ANSWER:\W*(.+)", text, re.I)
        return lines[-1] if lines else ""


def grade(q: dict, text: str | None) -> bool:
    """Grade only the answer itself, so quoting the notes does not count as answering."""
    a = answer_of(text).lower()
    if q.get("absent"):  # the notes cannot answer this one; the right answer is to say so
        return bool(re.search(r"\bnot\b|n't|\bno\b|unknown|unavailable|none", a))
    return bool(a) and all(s in a for s in q["all"]) and not any(s in a for s in q["none"])
