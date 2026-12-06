"""Stamp a UI release: app.json version, ui/dist/build.mjs (VERSION, BUILD, UI_HASH) and every sibling
import specifier (`./x.mjs?v=<BUILD>`).

    python tools/stamp_build.py 0.1.1        # new version, today's date, counter 1
    python tools/stamp_build.py              # same version, next counter (only for a re-stamp of the same release)

tests/test_build_stamp.py fails when ui/dist changed after the last stamp, so a UI change cannot ship without one.
The version must change when the UI hash changes (the host keys nothing on it today, but it is what the owner sees).
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "ui" / "dist"
BUILD_FILE = DIST / "build.mjs"
SPEC_RE = re.compile(r"(from '\./[A-Za-z0-9_\-]+\.mjs)\?v=[^']*'")
SIBLING_RE = re.compile(r"from '\./([A-Za-z0-9_\-]+\.mjs)(\?v=[^']*)?'")


def ui_files() -> list[Path]:
    return sorted(p for p in DIST.iterdir() if p.is_file() and p.name != "build.mjs" and p.suffix in (".mjs", ".js"))


def ui_hash() -> str:
    """Content hash of ui/dist without build.mjs, with the ?v= specifiers normalised away (they change per stamp)."""
    h = hashlib.sha256()
    for p in ui_files():
        text = SPEC_RE.sub(r"\1'", p.read_text("utf-8"))
        h.update(p.name.encode() + b"\0" + text.encode() + b"\0")
    return h.hexdigest()[:16]


def read_build() -> dict[str, str]:
    text = BUILD_FILE.read_text("utf-8")
    return {k: re.search(rf"export const {k} = '([^']*)'", text).group(1) for k in ("VERSION", "BUILD", "UI_HASH")}


def main(argv: list[str]) -> int:
    cur = read_build()
    version = argv[1] if len(argv) > 1 else cur["VERSION"]
    new_hash = ui_hash()
    if new_hash != cur["UI_HASH"] and cur["UI_HASH"] != "pending" and version == cur["VERSION"]:
        print(f"ui/dist changed since {cur['BUILD']}: pass a new version, e.g. python tools/stamp_build.py <x.y.z>")
        return 2
    day = _dt.date.today().strftime("%Y%m%d")
    n = 1
    m = re.fullmatch(rf"{re.escape(version)}-{day}\.(\d+)", cur["BUILD"])
    if m:
        n = int(m.group(1)) + 1
    build = f"{version}-{day}.{n}"
    for p in ui_files():
        text = p.read_text("utf-8")
        new = SIBLING_RE.sub(lambda mm: f"from './{mm.group(1)}?v={build}'", text)
        if new != text:
            p.write_text(new, "utf-8")
    text = BUILD_FILE.read_text("utf-8")
    text = re.sub(r"export const VERSION = '[^']*'", f"export const VERSION = '{version}'", text)
    text = re.sub(r"export const BUILD = '[^']*'", f"export const BUILD = '{build}'", text)
    text = re.sub(r"export const UI_HASH = '[^']*'", f"export const UI_HASH = '{ui_hash()}'", text)
    BUILD_FILE.write_text(text, "utf-8")
    manifest = ROOT / "app.json"
    raw = manifest.read_text("utf-8")
    manifest.write_text(re.sub(r'"version": "[^"]*"', f'"version": "{version}"', raw, count=1), "utf-8")
    json.loads(manifest.read_text("utf-8"))  # still valid JSON
    print(f"stamped {build} hash={ui_hash()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
