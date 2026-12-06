"""Prepare a release. Never commits, tags, pushes or creates a GitHub release.

    python3 tools/release.py 0.1.2            # stamp the UI, add an empty CHANGELOG section for today
    python3 tools/release.py --notes 0.1.2    # print that version's CHANGELOG section (the GitHub release notes)
    python3 tools/release.py --check v0.1.2   # exit 1 unless the tag matches app.json and has a CHANGELOG section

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
    r = subprocess.run([sys.executable, str(ROOT / "tools" / "stamp_build.py"), version], cwd=ROOT)
    if r.returncode:
        return r.returncode
    marker = re.search(r"^## \[", text, re.M)
    new = f"## [{version}] - {_dt.date.today().isoformat()}\n\nTODO: one sentence on what changed for the user.\n\n### Fixes\n\n- TODO\n\n"
    CHANGELOG.write_text(text[: marker.start()] + new + text[marker.start():], "utf-8")
    print(f"stamped {version}; fill in the TODO lines in CHANGELOG.md, then follow RELEASING.md")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--notes":
        body = section(CHANGELOG.read_text("utf-8"), argv[2])
        if not body or "TODO" in body:
            print(f"no finished CHANGELOG section for {argv[2]}", file=sys.stderr)
            return 1
        print(body)
        return 0
    if len(argv) == 3 and argv[1] == "--check":
        tag = argv[2]
        if tag != f"v{app_version()}":
            print(f"tag {tag} does not match app.json version {app_version()}", file=sys.stderr)
            return 1
        body = section(CHANGELOG.read_text("utf-8"), tag[1:])
        if not body or "TODO" in body:
            print(f"no finished CHANGELOG section for {tag[1:]}", file=sys.stderr)
            return 1
        return 0
    if len(argv) == 2 and not argv[1].startswith("-"):
        return prepare(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
