import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from triage.config import Config
from triage.safety import SafetyKernel


def kernel(**cfg_over):
    cfg = Config()
    for key, value in cfg_over.items():
        setattr(cfg, key, value)
    return SafetyKernel(cfg)


class TestSafetyKernel(unittest.TestCase):
    def test_allowlisted_action_ok(self):
        k = kernel()
        self.assertTrue(k.authorize(
            {"type": "add_label", "pr": 1, "label": "size/S"}).allowed)

    def test_merge_does_not_exist(self):
        k = kernel()
        for forbidden in ("merge", "close", "delete_branch", "approve",
                          "force_push", "assign", "edit_pr"):
            decision = k.authorize({"type": forbidden, "pr": 1})
            self.assertFalse(decision.allowed, forbidden)

    def test_label_allowlist(self):
        k = kernel()
        self.assertFalse(k.authorize(
            {"type": "add_label", "pr": 1, "label": "admin-override"}).allowed)
        self.assertTrue(k.authorize(
            {"type": "add_label", "pr": 1, "label": "security-review"}).allowed)

    def test_action_cap(self):
        k = kernel(max_actions_per_run=2)
        action = {"type": "add_label", "pr": 1, "label": "size/S"}
        self.assertTrue(k.authorize(action).allowed)
        k.record_execution()
        self.assertTrue(k.authorize(action).allowed)
        k.record_execution()
        self.assertFalse(k.authorize(action).allowed)

    def test_kill_switch_env(self):
        k = kernel(kill_switch_env=True)
        self.assertTrue(k.kill_switch_active())
        self.assertFalse(k.authorize(
            {"type": "add_label", "pr": 1, "label": "size/S"}).allowed)

    def test_kill_switch_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            stop = os.path.join(tmp, "STOP")
            k = kernel(stop_file=stop)
            self.assertFalse(k.kill_switch_active())
            with open(stop, "w") as fh:
                fh.write("stop")
            self.assertTrue(k.kill_switch_active())

    def test_oversized_comment_denied(self):
        k = kernel()
        self.assertFalse(k.authorize(
            {"type": "post_comment", "pr": 1, "body": "x" * 5000}).allowed)


if __name__ == "__main__":
    unittest.main()
