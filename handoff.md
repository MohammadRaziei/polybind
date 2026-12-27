# polybind handoff

For the next working session. Read [`spec.md`](spec.md) first (the contract), then this file. User documentation is in
[`README.md`](README.md), history in [`CHANGELOG.md`](CHANGELOG.md). Keep feature descriptions there, not here.

Repository: `github.com/mohammadraziei/polybind`, branch `master`.

## Working rules of the owner

- Reply in Persian; code, commands and file contents in English. No Persian text inside code blocks.
- Design first: discuss, wait for "continue", then code. Do not reopen decisions recorded in `spec.md`.
- Start from the latest remote commit (`git fetch` first).
- Build and test through CMake: `cmake -S . -B /tmp/pb-build && ctest --test-dir /tmp/pb-build --output-on-failure`.
- Deliver a zip of the whole project every time.
- Measure results and say plainly what was not run. Mutation-check every new test.
- Keep `spec.md` and the code in step, in the same change.

## State

- Version 0.13.0 in `pyproject.toml` and the changelog. Latest tag seen: `v0.12.1`: 0.13.0 is not released yet, so new changes go into its changelog section.
- CI (`.github/workflows`): builds the wheel and runs `ctest` on Linux, Python 3.11. A `v*` tag publishes to PyPI.

## Open work

1. CI matrix: Windows, macOS, Python 3.9 to 3.13. This is also the only way to verify shipping libraries there.
2. `[[wrap.stubs]]` for `wrap` (milestone M6).
3. `polybind build` (spec 19): try `build python` on a real native project, and on Windows and macOS.
4. Dispatch: pybind11 backend; `POLYBIND_LINT` as a setting (spec 15).
5. Build plugin: groups cannot be selected at build time; minimum scikit-build-core version unknown (spec 7.2).
6. `deps add`: read targets, Git URL and run-time need from a package that declares them (spec 17).
7. Fetched dependencies' own `install()` rules join ours (spec 8).
8. Open questions: spec 14.

9. `test_version_satisfies_rejects_what_it_cannot_do` failed once in a parallel run on 3.13 and passed alone.

## Planned for 0.14.0

The `lock` key and `--config FILE` (spec 9, proposed).

## To verify

- Whether httpp and libspeech have been migrated to polybind (not done when last checked in an earlier session).
