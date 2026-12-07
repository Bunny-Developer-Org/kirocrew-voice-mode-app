import json
import unittest
from pathlib import Path

M = json.loads((Path(__file__).resolve().parent.parent / "app.json").read_text())


class PlatformDeclarationTests(unittest.TestCase):
    def test_macos_and_linux_declared_and_only_known_values(self):
        os_list = M["platform"]["os"]
        self.assertIn("macos", os_list)
        self.assertIn("linux", os_list)
        # Mirrors KiroCrew's validator (manifest_sections.py): lowercase, from this set.
        self.assertLessEqual(set(os_list), {"macos", "linux", "windows"})


if __name__ == "__main__":
    unittest.main()
