# Contributing

This is a personal project with no formal process, only a few ground rules.

## Ground rules

1. **The current gate must be green before committing.** For day-to-day work run
   `bash tools/checkall.sh` (smoke by default), `--case`, or `--micro`; before
   merging run `bash tools/checkall.sh --merge` (one cold self-build plus the
   full O0/O2 corpus and oracle comparison). The old `ctest --preset dev` and
   `tests/run_tests.sh` no longer represent the native gate.
2. **Changes to compiler sources (especially backend/optimizer) require the
   merge tier.** `bash tools/checkall.sh --merge` compares both optimization
   tiers; use `--case`/`--micro` for faster feedback while developing. Old
   `python3 tests/diff/run_diff.py` and `tools/difftest.sh` are manual
   comparison tools only.
3. **Type checker changes require the standard-library baseline** to confirm
   real code is not misclassified. See the frontend robustness baseline in
   [docs/reference/compatibility.md](docs/reference/compatibility.md).
4. **Never relax a check just to make a test pass.** Negative tests exist to
   prevent exactly that.
5. **Keep docs in sync with code.** Any change to IR instructions, runtime
   functions, semantics, or calling conventions must update the matching doc.
   The maintenance rules are in [docs/index.md](docs/index.md#documentation-rules).
6. **No dead code.** An empty `switch` branch is more dangerous than a missing
   feature: it turns an error into silent behavior.

## Workflow

Use `bash tools/checkall.sh --dev` (build only) or the default smoke run during
iteration. Before merging run `bash tools/checkall.sh --merge` once; it builds
and runs all checks, so a separate CTest run is unnecessary. Use `--release` for
releases. See [docs/development/testing.md](docs/development/testing.md) for the
native gate tiers.

Write commit messages as one sentence explaining what changed and why; no fixed
format is required.

## Versioning

Since `0.953.0` the project follows [Semantic Versioning 2.0.0](https://semver.org/):
versions are `MAJOR.MINOR.PATCH` and release tags are `vX.Y.Z`.

- During `0.x` the public interface is not frozen: new capabilities or breaking
  changes bump MINOR, backward-compatible fixes bump PATCH; `1.0.0` marks the
  first stable public interface.
- Pre-releases use a `-rc.N` suffix; version numbers have no leading zeros and
  build metadata is not written into release tags.
- The single source of truth is the first `## [X.Y.Z]` entry in `CHANGELOG.md`;
  `pyadamas --version`, `deps --json`, and release package names read it.
- Historical `0.952` and earlier versions keep their original form.

## Adding features

Check [docs/design/roadmap.md](docs/design/roadmap.md) for priorities and
stages first; they are ordered by benefit and dependencies. Steps for adding a
new syntax form, IR instruction, or runtime function are in
[docs/development/development.md](docs/development/development.md).

Decide whether a feature belongs in the frontend (`check` should reject it) or
the backend (`build` should reject it): **frontend permissive, backend strict**.
The frontend is responsible for obvious syntax and type errors; the backend
decides whether the code can be compiled now. Valid real-world code that is not
yet supported must not be rejected by the frontend.

## Code style

Follow the surrounding code; there is no formatter. The hard rules are in
[docs/development/development.md](docs/development/development.md). The most
important one: **comments explain why, not what**.

## License

Unless you explicitly state otherwise, contributions intentionally submitted
for inclusion in this project are licensed under section 5 of the
[Apache 2.0-NC License](LICENSE). Existing separate license agreements remain in
effect. Confirm you have the right to license your contribution under these
terms and preserve third-party copyright and license notices.
