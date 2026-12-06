"""Prepare a release. Never commits, tags, pushes or creates a GitHub release.

    python3 tools/release.py 0.1.2            # [Unreleased] -> [0.1.2] - today, bump app.json, clean (non-dev) stamp
    python3 tools/release.py --notes 0.1.2    # print that version's CHANGELOG section (the GitHub release notes)
    python3 tools/release.py --check v0.1.2   # exit 1 unless the tag matches app.json, has a finished CHANGELOG
                                              # section, [Unreleased] is empty and the UI build is not a dev build

KiroCrew's own CHANGELOG uses `## [X.Y.Z] - YYYY-MM-DD`; this file uses the same heading.
"""

from __future__ import annotations

import datetime as _dt
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
HEADING_RE = re.compile(r"^##\s+\[(?P<version>[^\]]+)\](?:\s*[—–-]\s*(?P<date>\d{4}-\d{2}-\d{2}))?\s*$")


def section(text: str, version: str) -> str | None:
    """Body of the `## [version]` section (heading excluded), or None. Any later `## ` heading ends it."""
    body: list[str] | None = None
    for line in text.splitlines():
        m = HEADING_RE.match(line)
        if body is not None and (m or line.startswith("## ")):
            break
        if m and m.group("version") == version:
            body = []
        elif body is not None:
            body.append(line)
    return None if body is None else "\n".join(body).strip()


def app_version() -> str:
    return json.loads((ROOT / "app.json").read_text("utf-8"))["version"]


def prepare(version: str) -> int:
    if not VERSION_RE.fullmatch(version):
        print(f"version must be X.Y.Z, got {version!r}")
        return 2
    text = CHANGELOG.read_text("utf-8")
    if section(text, version) is not None:
        print(f"CHANGELOG.md already has a section for {version}")
        return 2
    new_text = promote_unreleased(text, version, _dt.date.today().isoformat())
    if new_text is None:
        print("CHANGELOG.md has no entries under ## [Unreleased]: add them first (see RELEASING.md)")
        return 2
    # Clean release stamp: app.json version, BUILD = <version>-<date>.<n>, hash and ?v specifiers.
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "stamp_build.py"), version], cwd=ROOT)
    if r.returncode:
        return r.returncode
    CHANGELOG.write_text(new_text, "utf-8")
    print(f"stamped {version}; [Unreleased] is now [{version}]. Add a one-sentence summary under the heading, "
          "then follow RELEASING.md")
    return 0


UNRELEASED_RE = re.compile(r"^## \[Unreleased\][ \t]*\n", re.M)


def promote_unreleased(text: str, version: str, date: str) -> str | None:
    """`## [Unreleased]` becomes `## [version] - date`, with a fresh empty Unreleased above it. None if it is empty."""
    m = UNRELEASED_RE.search(text)
    if m is None or not section(text, "Unreleased"):
        return None
    return text[: m.start()] + f"## [Unreleased]\n\n## [{version}] - {date}\n" + text[m.end():]


def check(tag: str, root: Path = ROOT) -> str | None:
    """Why `tag` cannot be released from this tree, or None. Used by release.yml before it publishes."""
    version = json.loads((root / "app.json").read_text("utf-8"))["version"]
    if tag != f"v{version}":
        return f"tag {tag} does not match app.json version {version}"
    text = (root / "CHANGELOG.md").read_text("utf-8")
    body = section(text, version)
    if not body or "TODO" in body:
        return f"no finished CHANGELOG section for {version}"
    unreleased = section(text, "Unreleased")
    if unreleased:
        return "CHANGELOG.md has entries under [Unreleased]: run tools/release.py <x.y.z> first"
    m = re.search(r"export const BUILD = '([^']*)'", (root / "ui" / "dist" / "build.mjs").read_text("utf-8"))
    if m is None or "+dev." in m.group(1):
        return f"ui/dist/build.mjs holds a dev build ({m.group(1) if m else '?'}): run tools/release.py <x.y.z> first"
    return None


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--notes":
        body = section(CHANGELOG.read_text("utf-8"), argv[2])
        if not body or "TODO" in body:
            print(f"no finished CHANGELOG section for {argv[2]}", file=sys.stderr)
            return 1
        print(body)
        return 0
    if len(argv) == 3 and argv[1] == "--check":
        why = check(argv[2])
        if why:
            print(why, file=sys.stderr)
            return 1
        return 0
    if len(argv) == 2 and not argv[1].startswith("-"):
        return prepare(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
