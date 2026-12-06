"""Offline mirror of the KiroCrewApps readiness rules (R1, R2, R4, R5) plus the manifest rules
the platform validator enforces.

KiroCrew installs an app by plain `git clone` and copy: no build, no hooks. So every file the
manifest names has to be tracked by git (not just present on disk) and not ignored.
Rules: https://github.com/kirodotdev/KiroCrewApps/blob/main/review/app-readiness-rules.md
Platform rules: kiro_crew/apps/manifest.py AppManifest.validate (installed 0.15.0rc4); the PyPI package
named `kirocrew` is an empty placeholder, so the platform validator cannot be installed in CI and the
checks it makes on this manifest are repeated here (see PlatformRulesTests).
"""

import fnmatch
import json
import re
import subprocess
import unittest
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
M = json.loads((ROOT / "app.json").read_text(encoding="utf-8"))

KEBAB_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+([+-]|$)")
STATUS_PATH_RE = re.compile(r"^[a-z0-9][a-z0-9/_-]{0,63}$")
MAX_SESSION_CONTROLS = 2
# Install-time artifacts and credential files that must never be committed (R5).
FORBIDDEN_NAMES = {".app_secret", "installed.json", "app-crons.json"}
FORBIDDEN_DIRS = {"data", "secrets"}


def _git(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=False)


def _in_git_checkout() -> bool:
    try:
        r = _git("rev-parse", "--is-inside-work-tree")
    except OSError:
        return False
    return r.returncode == 0 and r.stdout.strip() == "true"


def _tracked() -> set[str]:
    return set(_git("ls-files", "-z").stdout.split("\0")) - {""}


def _paths(value) -> list[str]:
    """A manifest field that is a string, a list of strings, or absent, as a list of strings."""
    if value is None:
        return []
    return [value] if isinstance(value, str) else [v for v in value if isinstance(v, str)]


def manifest_files() -> list[tuple[str, str]]:
    """(manifest field, repo-relative path) for every file the manifest references.

    The gateway serves `/apps/<name>/ui/<path>` from `<app>/ui/`, so UI entries resolve under ui/.
    """
    out: list[tuple[str, str]] = []

    def add(label: str, rel: str, base: str = "") -> None:
        out.append((label, str(PurePosixPath(base) / rel) if base else rel))

    if M.get("backend", {}).get("entryPoint"):
        add("backend.entryPoint", M["backend"]["entryPoint"])
    ui = M.get("ui", {})
    if ui.get("entry"):
        add("ui.entry", ui["entry"], "ui")
    for page in ui.get("pages", []):
        if page.get("entryPoint"):
            add("ui.pages[].entryPoint", page["entryPoint"], "ui")
        icon_url = page.get("iconUrl")
        if icon_url and ("/" in icon_url or "." in icon_url):
            add("ui.pages[].iconUrl", icon_url, "ui")
    contributes = M.get("contributes", {})
    for tab in contributes.get("panelTabs", []):
        add("contributes.panelTabs[].entry", tab["entry"], "ui")
    for ctl in contributes.get("sessionControls", []):
        add("contributes.sessionControls[].entryPoint", ctl["entryPoint"], "ui")
    for skill in _paths(M.get("skills")):
        add("skills[]", f"{skill.rstrip('/')}/SKILL.md")
    setup = M.get("setup", {})
    for key in ("onInstall", "onUninstall"):
        if setup.get(key):
            add(f"setup.{key}", setup[key])
    for key in ("iconPath", "heroImage"):
        if M.get(key):
            add(key, M[key])
    for shot in M.get("screenshots", []) or []:
        add("screenshots[]", shot if isinstance(shot, str) else shot.get("path", ""))
    return out


def _sibling_imports() -> list[tuple[str, str]]:
    """Relative imports between ui/dist modules: they load from the same committed folder."""
    out = []
    for f in sorted((ROOT / "ui" / "dist").glob("*.mjs")):
        for spec in re.findall(r"""(?:from|import)\s*\(?\s*['"](\./[^'"]+)['"]""", f.read_text(encoding="utf-8")):
            out.append((f"{f.name} imports", str(PurePosixPath("ui/dist") / spec[2:].split("?")[0])))
    return out


class ReadinessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not _in_git_checkout():
            raise unittest.SkipTest("not a git checkout: readiness rules are about tracked files")
        cls.tracked = _tracked()

    def test_manifest_references_something(self):
        self.assertGreaterEqual(len(manifest_files()), 5)

    def test_r1_every_manifest_path_is_tracked_and_not_ignored(self):
        for label, rel in manifest_files() + _sibling_imports():
            with self.subTest(label=label, path=rel):
                self.assertTrue(rel and (ROOT / rel).is_file(), f"{label}: {rel!r} is not a file")
                self.assertIn(rel, self.tracked, f"{label}: {rel} is not committed, a plain clone would not have it")
                ignored = _git("check-ignore", "-q", "--no-index", rel)
                self.assertEqual(ignored.returncode, 1, f"{label}: {rel} matches a .gitignore rule")

    def test_r1_ignore_rules_do_not_hide_ui_dist(self):
        for f in (ROOT / "ui" / "dist").iterdir():
            rel = f"ui/dist/{f.name}"
            self.assertIn(rel, self.tracked)

    def test_r5_no_install_artifacts_or_secrets_tracked(self):
        bad = []
        for path in self.tracked:
            parts = PurePosixPath(path).parts
            name = parts[-1]
            if (name in FORBIDDEN_NAMES or name == ".env" or name.startswith(".env.")
                    or parts[0] in FORBIDDEN_DIRS or "secrets" in parts[:-1]):
                bad.append(path)
        self.assertEqual(bad, [])

    def test_r5_no_credential_shaped_content_in_tracked_text_files(self):
        # Provider key formats only; test fixtures use obviously fake values.
        pattern = re.compile(r"AIza[0-9A-Za-z_\-]{35}|xai-[0-9A-Za-z]{40,}|gh[pousr]_[0-9A-Za-z]{36,}"
                             r"|AKIA[0-9A-Z]{16}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
        hits = []
        for path in sorted(self.tracked):
            if PurePosixPath(path).suffix in {".png", ".gif", ".mp4", ".jpg", ".jpeg", ".webp", ".ico"}:
                continue
            try:
                text = (ROOT / path).read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if pattern.search(text):
                hits.append(path)
        self.assertEqual(hits, [])


class ManifestShapeTests(unittest.TestCase):
    """R2 and R4 need no git."""

    def test_r2_permissions_is_an_object_keyed_by_dimension(self):
        self.assertIsInstance(M.get("permissions"), dict)

    def test_r2_ui_entries_are_es_modules(self):
        entries = [M["ui"]["entry"]] if M.get("ui", {}).get("entry") else []
        entries += [t["entry"] for t in M.get("contributes", {}).get("panelTabs", [])]
        entries += [c["entryPoint"] for c in M.get("contributes", {}).get("sessionControls", [])]
        self.assertTrue(entries)
        for e in entries:
            self.assertTrue(e.endswith(".mjs"), e)

    def test_r2_skills_are_plain_string_paths(self):
        skills = M.get("skills", [])
        self.assertIsInstance(skills, list)
        for s in skills:
            self.assertIsInstance(s, str)

    def test_r4_icon_path_exists_and_is_png(self):
        icon = M.get("iconPath")
        self.assertTrue(icon, "iconPath is missing: the store listing gets a placeholder icon")
        self.assertTrue(icon.endswith(".png"), "the store icon must not be an SVG")
        self.assertTrue((ROOT / icon).is_file())

    def test_r4_display_refs_are_repo_relative(self):
        refs = [M[k] for k in ("iconPath", "heroImage") if M.get(k)]
        for shot in M.get("screenshots", []) or []:
            refs.append(shot if isinstance(shot, str) else shot.get("path", ""))
        for ref in refs:
            with self.subTest(ref=ref):
                self.assertFalse(ref.startswith(("/", "http:", "https:")), "absolute refs are dropped at publish")
                self.assertNotIn("..", PurePosixPath(ref).parts)
                self.assertTrue((ROOT / ref).is_file())


class PlatformRulesTests(unittest.TestCase):
    """The checks AppManifest.validate (installed KiroCrew 0.15.0rc4) makes on this manifest."""

    def test_required_fields(self):
        for key in ("name", "version", "displayName", "description"):
            self.assertTrue(M.get(key), f"missing required field: {key}")

    def test_name_is_kebab_case_and_version_is_semver(self):
        self.assertRegex(M["name"], KEBAB_RE)
        self.assertRegex(M["version"], SEMVER_RE)

    def test_resource_paths_are_contained(self):
        # Platform rule: relative, no '..' segment, stays inside the app root.
        every = [rel for _, rel in manifest_files()]
        every += [M["backend"]["entryPoint"], M["ui"]["entry"]]
        for rel in every:
            with self.subTest(path=rel):
                p = PurePosixPath(rel)
                self.assertFalse(p.is_absolute() or rel.startswith("\\"))
                self.assertNotIn("..", p.parts)
                resolved = (ROOT / rel).resolve()
                self.assertTrue(resolved.is_relative_to(ROOT.resolve()))

    def test_ui_pages_have_route_and_label(self):
        for page in M.get("ui", {}).get("pages", []):
            self.assertTrue(page.get("route"))
            self.assertTrue(page.get("label"))

    def test_session_controls(self):
        controls = M.get("contributes", {}).get("sessionControls", [])
        self.assertLessEqual(len(controls), MAX_SESSION_CONTROLS)
        seen = set()
        for c in controls:
            self.assertRegex(c["id"], KEBAB_RE)
            self.assertNotIn(c["id"], seen)
            seen.add(c["id"])
            self.assertTrue(c.get("entryPoint"))
            if c.get("statusPath"):
                self.assertRegex(c["statusPath"], STATUS_PATH_RE)

    def test_permission_grants_are_literal_booleans_or_lists(self):
        # The platform grants a capability only on a literal `true`: "false" or 1 would deny.
        for key, value in M["permissions"].items():
            self.assertIsInstance(value, (bool, list), key)

    def test_gitignore_patterns_are_not_hiding_manifest_paths_lexically(self):
        # Same as R1 but without git: usable where the checkout has no .git (source archive).
        gi = ROOT / ".gitignore"
        patterns = [ln.strip() for ln in gi.read_text(encoding="utf-8").splitlines()
                    if ln.strip() and not ln.startswith(("#", "!"))] if gi.is_file() else []
        for label, rel in manifest_files():
            for pat in patterns:
                bare = pat.strip("/")
                hit = fnmatch.fnmatch(rel, bare) or fnmatch.fnmatch(PurePosixPath(rel).name, bare) \
                    or (pat.endswith("/") and bare in PurePosixPath(rel).parts[:-1])
                self.assertFalse(hit, f"{label}: {rel} matches .gitignore pattern {pat!r}")


if __name__ == "__main__":
    unittest.main()
