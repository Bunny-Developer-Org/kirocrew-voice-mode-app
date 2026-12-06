"""Voice page onboarding: Settings is the default tab, the test page says what it is, getting started shows until a
key is saved, and the active tab keeps its contrast on hover. Runs the real ui/dist modules under node."""

import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipUnless(shutil.which("node"), "node not installed")
class OnboardingNodeTests(unittest.TestCase):
    def test_real_page_and_settings(self):
        r = subprocess.run(["node", "--no-deprecation", "--import", str(ROOT / "tests" / "node_stubs" / "register.mjs"),
                            str(ROOT / "tests" / "onboarding_check.mjs")], capture_output=True, text=True, timeout=60, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("onboarding checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
