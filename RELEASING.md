# Releasing Voice Mode

Voice Mode releases the way KiroCrew does: one shared `CHANGELOG.md` with `## [X.Y.Z] - YYYY-MM-DD` sections, a plain `X.Y.Z` version, a `vX.Y.Z` git tag, and a tag-triggered `release.yml` workflow that publishes the GitHub release. The owner pushes master and the tag, because agent pushes to master are blocked by KiroCrew policy.

## Rules

- `app.json` `version` is `MAJOR.MINOR.PATCH`. KiroCrew's updater compares only this field, so a release that should reach installed copies must raise it.
- The tag is `v` plus that version, for example `v0.1.2`.
- Fixes between releases do NOT bump the version. Each fix adds its entry under `## [Unreleased]` at the top of `CHANGELOG.md` and, if it touched `ui/dist`, runs `python3 tools/stamp_build.py --dev`. That keeps the `app.json` version and writes a dev build id `<version>+dev.<YYYYMMDD>.<n>` (plus the UI hash and the `?v=` import specifiers), so `tests/test_build_stamp.py` stays green. Commit the fix with its entry and the stamp.
- A release stamp needs a new version: `tools/stamp_build.py` (without `--dev`) refuses the same version after the UI changed or while the build is a dev build. `tools/release.py --check` (run by `release.yml`) refuses a tag while `[Unreleased]` has entries or `ui/dist/build.mjs` holds a dev build.
- The release is gated by CI. `.github/workflows/ci.yml` runs on every push to master and every pull request. `.github/workflows/release.yml` runs on a `v*` tag, runs the same CI workflow first (offline suite on ubuntu and macOS, readiness checks, ruff, actionlint), and creates the GitHub release only if it passes, using the changelog section as the notes. Only the release job has `contents: write`. Actions are pinned by commit SHA (Dependabot proposes bumps). `codeql.yml` runs separately on push, pull requests and weekly, and does not gate the release. CI dependencies are in `tests/requirements.txt`.
- The offline suite skips the tests that need the installed KiroCrew platform (`VOICE_MODE_PARITY=1`). Run those locally before a release: `VOICE_MODE_PARITY=1 /path/to/kirocrew-python -m unittest discover -s tests`.

## Steps

1. Start from a clean, current `master`: `git switch master`, `git pull --ff-only`, `git status --short`.
2. Prepare: `python3 tools/release.py 0.1.3`. It refuses if `## [Unreleased]` is empty. Otherwise it bumps `app.json` and does a clean (non-dev) stamp with `tools/stamp_build.py 0.1.3`. It renames the Unreleased section to `## [0.1.3] - <today>` and leaves a new empty `## [Unreleased]` above it. It commits, tags and pushes nothing.
3. Add one sentence on what changed for the user under the new heading. Keep the `###` groups (Talk, Settings, Diagnostics, Fixes, Documentation) with the names shown on screen.
4. Run the offline suite: `python3 -m unittest discover -s tests`. `tests/test_changelog.py` fails if `app.json` has no finished matching section.
5. Commit: `git add app.json CHANGELOG.md ui/dist`, then `git commit -m "chore(release): 0.1.2"`.
6. The owner pushes master: `git push origin HEAD:master`. Wait for the CI run on that commit to turn green: `gh run list --commit <sha>`.
7. Tag that commit: `git tag -a v0.1.2 -m "Voice Mode 0.1.2"`, then the owner runs `git push origin v0.1.2`.
8. `release.yml` runs the tests again, checks that the tag equals `v` plus the `app.json` version and that the changelog section is finished, then runs `gh release create v0.1.2 --verify-tag --notes-file <changelog section>`. Follow it with `gh run watch` or `gh release view v0.1.2`. No assets are attached: KiroCrew installs a plain clone and the built UI is committed in `ui/dist`.
9. Update the installed copy: in KiroCrew press Update on Apps, Voice Mode (or run `kirocrew app update voice-mode` in your own terminal), then disable and re-enable the app and reload the dashboard.

If `release.yml` fails, fix master, delete the tag (`git push origin :refs/tags/v0.1.2` and `git tag -d v0.1.2`), and tag the fixed commit.
