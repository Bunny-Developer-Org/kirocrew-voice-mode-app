import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class StoreUnderNodeTests(unittest.TestCase):
    def test_voice_store_reducer_and_failure_cleanup(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        r = subprocess.run([node, str(ROOT / "tests" / "store_check.mjs")], capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("store checks ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
