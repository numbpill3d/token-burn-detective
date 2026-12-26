import importlib.util, json, os, sys, tempfile, types, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor")); sys.path.insert(0, str(ROOT / "bench"))
os.environ["BURN_LOG"] = tempfile.mktemp()
spec = importlib.util.spec_from_file_location("bd", ROOT / "profile/plugins/burn_detective/__init__.py",
    submodule_search_locations=[str(ROOT / "profile/plugins/burn_detective")])
bd = importlib.util.module_from_spec(spec); sys.modules["bd"] = bd; spec.loader.exec_module(bd)
import make_vault, run, sentry_sdk
from sentry_sdk.transport import Transport
NS = types.SimpleNamespace
SPECS = {"read_file": {"path"}, "search_files": {"pattern"}}

def call(name, args, repaired=False):
    return NS(id="c1", function=NS(name=name, arguments=args, args_repaired=repaired))

class Capture(Transport):
    spans = []
    def capture_envelope(self, env):
        for item in env.items:
            if item.type == "span": Capture.spans += json.loads(item.get_bytes())["items"]

class Diagnose(unittest.TestCase):
    def p(self, calls, content=None, seen=None): return bd.problems(calls, content, SPECS, set() if seen is None else seen)
    def test_clean(self): self.assertEqual(self.p([call("read_file", '{"path":"a"}')]), [])
    def test_bad_json(self): self.assertEqual(self.p([call("read_file", '{"path": a')]), ["malformed_json"])
    def test_repaired(self): self.assertEqual(self.p([call("read_file", '{"path":"a"}', True)]), ["malformed_json_repaired"])
    def test_unknown(self): self.assertEqual(self.p([call("open_note", "{}")]), ["unknown_tool"])
    def test_missing(self): self.assertEqual(self.p([call("read_file", "{}")]), ["missing_required_arg"])
    def test_leak(self): self.assertEqual(self.p([], 'ok {"name": "read_file", "arguments": {}}'), ["tool_call_leaked_as_text"])
    def test_plain_text(self): self.assertEqual(self.p([], "The answer is 14 uA."), [])
    def test_repeat(self):
        s = set(); self.p([call("read_file", '{"path":"a"}')], seen=s)
        self.assertEqual(self.p([call("read_file", '{"path": "a"}')], seen=s), ["repeated_call"])

class Router(unittest.TestCase):
    H = [("Hardware/Juniper board.md", 1.0, "# Juniper board\n- deep sleep current: 14 uA\n")]
    def test_grounded(self):
        g = lambda a: bd.prefilter.grounded(a, "What is the deep sleep current?", self.H)
        self.assertTrue(g("14 uA")); self.assertFalse(g("90 uA"))
        self.assertFalse(g("The current is not in the notes")); self.assertFalse(g("The gardener looks after flowers"))
    def test_coverage(self):
        self.assertEqual(bd.prefilter.coverage("What is the deep sleep current of the Juniper board?\n\nfolder", self.H), 1.0)
        self.assertEqual(bd.prefilter.coverage("Who waters plants?", []), 0.0)

class Grade(unittest.TestCase):
    Q = {"all": ["02:40", "read-only"], "none": ["teo"]}
    def test_unicode_hyphen(self): self.assertTrue(run.grade(self.Q, "ANSWER: 02:40, mount read\u2011only"))
    def test_only_answer_line(self): self.assertFalse(run.grade(self.Q, "02:40 read-only\nANSWER: unknown"))
    def test_structured(self):
        self.assertTrue(run.grade(self.Q, '{"found": true, "answer": "02:40, read-only"}'))
        self.assertFalse(run.grade(self.Q, '{"found": false, "answer": "02:40, read-only"}'))
    def test_forbidden(self): self.assertFalse(run.grade(self.Q, "ANSWER: 02:40 read-only teo"))

class Prefilter(unittest.TestCase):
    def test_recall(self):
        """Which answer notes land in the top 4; multi-hop misses are printed, not hidden."""
        need = {"q1": ["Hardware/Juniper board.md"], "q2": ["Decisions/2026-06 radio revisit.md"], "q3": ["Hardware/Pump.md"],
                "q4": ["Runbooks/Quill deploy.md", "Decisions/2026-04 static hosting.md"], "q5": ["Runbooks/Backups.md"]}
        with tempfile.TemporaryDirectory() as d:
            make_vault.main(Path(d)); miss = {}
            for q in json.loads((ROOT / "bench/questions.json").read_text())[:5]:  # q6-q8 are held out
                got = [n for n, _, _ in bd.prefilter.retrieve(Path(d), run.PROMPT.format(q=q["q"]))]
                if m := set(need[q["id"]]) - set(got): miss[q["id"]] = (sorted(m), got)
            print("prefilter misses:", miss)
            self.assertEqual(miss, {})

class Spans(unittest.TestCase):
    def test_tree(self):
        bd.init_sentry("https://k@example.invalid/1", transport=Capture)
        kw = dict(session_id="s1", model="m")
        bd.on_turn_start(turn_id="t", user_message="hi", **kw)
        bd.on_model_start(api_request_id="r1", provider="custom", request={"body": {"tools": [{"function": {"name": "read_file", "parameters": {"required": ["path"]}}}]}}, request_messages=[{"role": "user", "content": "hi"}], **kw)
        bd.on_model_end(session_id="s1", api_request_id="r1", usage={"prompt_tokens": 100, "output_tokens": 5}, assistant_message=NS(tool_calls=[call("read_file", "{}")], content=None))
        bd.on_tool_start("s1", "read_file", {}, "c1")
        bd.on_tool_end("s1", "read_file", {}, "c1", "boom", "error", "tool_error", "no path")
        bd.on_turn_end("s1", completed=True)
        by = {s["name"]: s for s in Capture.spans}
        self.assertEqual(set(by), {"invoke_agent hermes-vault", "chat m", "execute_tool read_file"})
        root = by["invoke_agent hermes-vault"]
        self.assertEqual({s["trace_id"] for s in Capture.spans}, {root["trace_id"]})
        for n in ("chat m", "execute_tool read_file"):
            self.assertEqual(by[n]["parent_span_id"], root["span_id"]); self.assertEqual(by[n]["status"], "error")
        a = {k: v["value"] for k, v in by["chat m"]["attributes"].items()}
        self.assertEqual(a["gen_ai.usage.input_tokens"], 100); self.assertEqual(a["gen_ai.conversation.id"], "s1")
        self.assertNotIn(os.uname().nodename, json.dumps(Capture.spans))
        self.assertNotIn("command_args", json.dumps(Capture.spans))

if __name__ == "__main__": unittest.main()
