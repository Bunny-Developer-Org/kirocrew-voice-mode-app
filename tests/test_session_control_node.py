"""Runs the REAL session-control.mjs against the REAL voice-store.mjs under node (regression for
'store.setHostRefresh is not a function'), and against an older store shape that lacks the helper."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "node not installed")
class SessionControlNodeTests(unittest.TestCase):
    def run_check(self, stale):
        env = dict(os.environ, VM_STALE_STORE="1" if stale else "0")
        r = subprocess.run(["node", "--import", str(ROOT / "tests" / "node_stubs" / "register.mjs"),
                            str(ROOT / "tests" / "session_control_check.mjs")],
                           capture_output=True, text=True, timeout=30, env=env, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_real_store_registers_host_refresh_and_start_runs(self):
        self.assertIn("session-control checks ok", self.run_check(False))

    def test_older_store_without_helper_does_not_block_start(self):
        self.assertIn("(stale store)", self.run_check(True))


if __name__ == "__main__":
    unittest.main()
