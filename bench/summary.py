"""Medians per model and arm from a runs log.  usage: summary.py [log]"""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from run import grade
rows = [json.loads(l) for l in Path(sys.argv[1] if len(sys.argv) > 1 else "results/runs.jsonl").read_text().splitlines()]
turns = {}
for r in rows:
    if r["kind"] == "turn":  # a routed run may hold two turns (local, then cloud): add them up
        old = turns.get(r["run"])
        turns[r["run"]] = r if not old else {**r, "labels": old["labels"] + r["labels"], **{k: old[k] + r[k] for k in
            ("model_calls", "tool_calls", "input_tokens", "output_tokens")}}
# Excluded: runs that hit the host's *daily* request quota. They measure the quota, not the agent.
quota = {r["run"] for r in rows if r["kind"] == "api_error" and "'type': 'requests'" in str(r["error"])}
questions = {q["id"]: q for q in json.loads((Path(__file__).parent / "questions.json").read_text())
             + json.loads((Path(__file__).parent / "questions_fallback.json").read_text())}
print("excluded for daily quota:", len(quota))
groups = defaultdict(list)
for r in rows:
    if r["kind"] == "result" and r["run"] not in quota:
        if r["run"] in turns:  # regrade from the stored answer so grader fixes apply to old runs
            r["correct"] = grade(questions[r["q"]], turns[r["run"]]["final"])
        groups[r["model"], r["arm"]].append((r, turns.get(r["run"])))
for (model, arm), g in sorted(groups.items(), key=lambda x: (x[0][0], ["before", "after", "routed"].index(x[0][1]))):
    t = [x for _, x in g if x]
    med = lambda k: median(x[k] for x in t) if t else "-"
    print(f"{model} {arm}: n={len(g)} correct={sum(r['correct'] for r, _ in g)}/{len(g)} no_turn_end={len(g) - len(t)} "
          f"fell_back={sum(bool(r.get('fell_back')) for r, _ in g)} wall={median(r['wall'] for r, _ in g)}s model_calls={med('model_calls')} tool_calls={med('tool_calls')} "
          f"in={med('input_tokens')} out={med('output_tokens')} problems={dict(Counter(l for x in t for l in x['labels']))}")
