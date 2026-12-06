"""Stamp a UI release: app.json version, ui/dist/build.mjs (VERSION, BUILD, UI_HASH) and every sibling
import specifier (`./x.mjs?v=<BUILD>`).

    python tools/stamp_build.py --dev        # a fix between releases: BUILD = <app.json version>+dev.<YYYYMMDD>.<n>
    python tools/stamp_build.py 0.1.3        # a release stamp (run by tools/release.py): new version, <ver>-<date>.<n>
    python tools/stamp_build.py              # same version, next counter (only an unchanged, non-dev re-stamp)

tests/test_build_stamp.py fails when ui/dist changed after the last stamp, so every UI change is stamped. A release
stamp needs a new version when the UI changed or the current build is a dev build; `release.py --check` refuses to
publish a dev build.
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


def is_dev(build: str) -> bool:
    """A between-releases build: `<version>+dev.<YYYYMMDD>.<n>`."""
    return re.fullmatch(r"\d+\.\d+\.\d+\+dev\.\d{8}\.\d+", build) is not None


def main(argv: list[str]) -> int:
    cur = read_build()
    args = [a for a in argv[1:] if a != "--dev"]
    dev = "--dev" in argv[1:]
    day = _dt.date.today().strftime("%Y%m%d")
    if dev:
        # Fixes between releases: keep the app.json version, mark the build as dev, refresh hash and ?v specifiers.
        if args:
            print("--dev keeps the app.json version; pass no version")
            return 2
        version = json.loads((ROOT / "app.json").read_text("utf-8"))["version"]
        m = re.fullmatch(rf"{re.escape(version)}\+dev\.{day}\.(\d+)", cur["BUILD"])
        build = f"{version}+dev.{day}.{int(m.group(1)) + 1 if m else 1}"
    else:
        version = args[0] if args else cur["VERSION"]
        if version == cur["VERSION"] and (is_dev(cur["BUILD"]) or (ui_hash() != cur["UI_HASH"] and cur["UI_HASH"] != "pending")):
            print(f"ui/dist changed since {cur['VERSION']} (build {cur['BUILD']}): a release stamp needs a new version "
                  "(python tools/release.py <x.y.z>); for a fix between releases use python tools/stamp_build.py --dev")
            return 2
        m = re.fullmatch(rf"{re.escape(version)}-{day}\.(\d+)", cur["BUILD"])
        build = f"{version}-{day}.{int(m.group(1)) + 1 if m else 1}"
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
