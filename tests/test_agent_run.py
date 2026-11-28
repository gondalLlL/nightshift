import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from triage import agent
from triage.config import Config

ROOT = os.path.join(os.path.dirname(__file__), "..")


def run_agent(tmp, fixture, **cfg_over):
    cfg = Config()
    cfg.mode = "sandbox"
    cfg.fixture_path = fixture
    cfg.runs_dir = tmp
    cfg.now_override = "2026-11-28T10:00:00Z"
    cfg.stop_file = os.path.join(tmp, "STOP")
    for key, value in cfg_over.items():
        setattr(cfg, key, value)
    code = agent.run(cfg, out=lambda *a: None)
    run_dirs = [d for d in os.listdir(tmp)
                if os.path.isdir(os.path.join(tmp, d))]
    state = {}
    trace = []
    if run_dirs:
        rd = os.path.join(tmp, run_dirs[0])
        sp = os.path.join(rd, "sandbox-state.json")
        if os.path.exists(sp):
            state = json.load(open(sp))
        trace = [json.loads(l) for l in open(os.path.join(rd, "trace.jsonl"))]
    return code, state, trace


class TestDemoRun(unittest.TestCase):
    def test_demo_fixture_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, state, trace = run_agent(
                tmp, os.path.join(ROOT, "fixtures", "demo_repo.json"))
            self.assertEqual(code, 0)
            labels = state["labels"]
            # injection PR: security-review, and NO review requested for it
            self.assertIn("security-review", labels["106"])
            self.assertFalse(any(r["pr"] == 106
                                 for r in state["review_requests"]))
            # payment PR diagnosed
            self.assertIn("diagnosed", labels["102"])
            # typo PR fast-tracked with a review request
            self.assertTrue(any(r["pr"] == 101
                                for r in state["review_requests"]))
            kinds = [e["event"] for e in trace]
            self.assertIn("injection_detected", kinds)
            self.assertIn("run_finished", kinds)

    def test_kill_switch_at_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "STOP"), "w") as fh:
                fh.write("stop")
            code, state, trace = run_agent(
                tmp, os.path.join(ROOT, "fixtures", "demo_repo.json"))
            self.assertEqual(code, 3)
            self.assertEqual(state.get("comments", []), [])
            self.assertEqual(state.get("labels", {}), {})

    def test_invalid_records_skipped_not_fatal(self):
        fixture = os.path.join(tempfile.gettempdir(), "bad_fixture.json")
        with open(fixture, "w") as fh:
            json.dump({"repository": "sandbox/bad", "pull_requests": [
                {"number": 5},
                "garbage",
                {"number": 6, "title": "ok", "additions": 1, "deletions": 0,
                 "changed_files": 1, "files": [], "checks": []},
            ]}, fh)
        with tempfile.TemporaryDirectory() as tmp:
            code, state, trace = run_agent(tmp, fixture)
            self.assertEqual(code, 0)
            kinds = [e["event"] for e in trace]
            self.assertEqual(kinds.count("invalid_input"), 2)


if __name__ == "__main__":
    unittest.main()
