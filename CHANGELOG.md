# Changelog

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Since `0.953.0` the project uses [Semantic Versioning 2.0.0](https://semver.org/):
versions are `MAJOR.MINOR.PATCH` and release tags are `vX.Y.Z`. During `0.x` the
public interface is not frozen: new capabilities or breaking changes bump MINOR,
backward-compatible fixes bump PATCH; `1.0.0` marks the first stable public
interface. Historical `0.952` and earlier version numbers are preserved as-is.

Early stages were not recorded entry by entry; from `0.4` onward entries are
recorded individually.

> **Historical archive**: per-version records for `0.952` and earlier were
> removed with the archive cleanup; this file keeps `0.953` and later.

<!-- Entries for 0.559-0.632 were lost in a file rollback on 2026-11-26 and were
not recovered; see `git log --oneline 0.559..0.632`. -->

## [0.954.1.20261228] - 2026-12-28

- **Windows release acceptance**: protect live values from index scratch
  registers, distinguish files from missing directories, support native link
  copying, read modification times in UTC and verify Windows CRT archive modes.
  Run layout with Git Bash,
  prepare the corpus scratch directory, serialize shared paths and preserve
  diagnostics. The earlier 0.954.0 tag did not publish binaries.

## [0.954.0.20261228] - 2026-12-28

- **Compiler correctness**: reject malformed syntax, unchecked union narrowing,
  unrelated class arguments and reachable missing returns. Preserve high-half
  unsigned conversions, invalidate conflicting fold facts and check exceptional
  definitions at the protected region rather than block exit.
- **Lower and backend**: share binding and conversion plans, isolate receiver
  specialization from analysis, and emit x86 call protection without patching
  assembly. Preserve odd-sized aggregate tails and SysV packed/union ABI rules.
- **Runtime**: split implementation units, repair tuple-pool index maintenance,
  and cover sorting, regular expressions, numeric containers and concurrency.
- **Driver**: bind target facts and tools per request, reject invalid targets,
  and publish complete module generations with dependency resolution evidence.
- **Library**: distinguish missing log, clock and RNG arguments; handle extreme
  statistics values, calendar bounds, oversized bisect probes and merge keys.
- **Validation and distribution**: add risk-based local selection, bounded Gate
  scheduling, stricter rejection and fixed-point reports, and release jobs tied
  to one verified tag commit across both platforms.

## [0.953.5.20261226] - 2026-12-26

- **Bootstrap seeds externalized**: `bootstrap/seeds/` archives were removed from
  the repository and are hosted on GitHub Release `bootstrap-seeds-20261226`;
  `seed.lock` adds `seed_url` / `win64_seed_url`, and `bootstrap/build.py`
  downloads into a user cache on demand (`PYADAMAS_SEED_CACHE` overrides). Both
  download and extraction verify the lock file's SHA-256; `PYADAMAS_OFFLINE=1`,
  `PYADAMAS_SEED_MIRROR`, and the existing `-DPYADAMAS_SEED` local override are
  supported.
- **Old seed removal**: removed historical seed locks, seed files, historical
  seed assets from GitHub Releases, and the old seed selection; oracle and reject
  comparisons now use the current locked seed.
- **CI/release**: Linux/Windows/cross acceptance and release workflows cache
  seeds; the `0.953.4.20261226` release publishes both Linux tar.gz and Windows
  x86_64 zip assets.

## [0.953.4.20261226] - 2026-12-26

> This release uses the date-suffixed version `0.953.4.20261226`.

- **Calls and coroutines**: module-level coroutines, async generators, and sync
  generators uniformly support `*args`/`**kwargs`/keyword-only/default
  parameters; fixed leading arguments no longer lose type inference in `*args`
  expansion calls; added `tests/run/coroutine_param_forms.py` covering results,
  exception types, evaluation order, background task cleanup, and repeated event
  loop starts.
- **Semantic gaps and container boundary**: added static `dict[str,float]` /
  `dict[int,float]` tags and static `list[str]` immortal-literal recognition;
  fixed `Optional[float]` `is None` and argument printing under O2; added
  `optional_bool_float_counterexample.py`, `dynamic_guard_static_str_literals.py`,
  and cross-module container layout regressions; bare container annotation
  initialization, default `None` sentinels, and global `None` assignments no
  longer trigger container guards.
- **CI and release**: synced bootstrap unit tests for the CLI default `-O2`;
  release workflow adds Windows x86_64 build, CTest, smoke, and
  `pyadamas-*-windows-x86_64.zip` assets (`tools/make_release_win.py`).

## [0.953.3.20261226] - 2026-12-26

> This release uses the date-suffixed version `0.953.3.20261226`.

- **Package management P0**: added `pyadamas.toml` manifests and deterministic
  `pyadamas.lock` lock files; path dependencies, exact git tag/rev dependencies,
  `resolve` / `fetch` / `gc` commands, `--locked` verification, and `ModuleMap`
  compilation consumption; CLI help and usage switched to subcommand style.
- **Container boundary checks**: sharing storage between static concrete
  containers and mutable dynamic containers is rejected at compile time; dynamic
  list/dict values entering static parameters, return values, `extend`, slice
  assignment, and dict unpacking get runtime per-element/per-key checks that
  raise `TypeError` before mutation and leave the original object unchanged;
  added `tests/run/container_boundary_equiv.py` and cross-module regressions; see
  `docs/reference/container-boundary.md`.
- **Compiler issues (pya-dogfood)**: fixed 11-16, 18-20, 22, 23 (module member
  tables and re-exported class construction, compile-time rejection of cyclic
  imports, int/float multi-return branches and declared-slot ABI, ifexp holes,
  `*args` forwarding and slice, `type()`, `@`/`__matmul__` syntax gaps, `slice`
  object fields using Optional[int] (`None` for omitted fields), `int | None`
  using the immortal `pa_dyn_none()` singleton box to distinguish None from 0,
  negative quiet NaN in lists and `struct.pack("<d", nan)` low-byte bias); also
  fixed tuple scalar elements boxed into the unknown domain on mixed returns,
  user bindings shadowing builtins (`abs`/`round`/`len`/`str`/`max`/`sum`/
  `issubclass`, etc.), function-value parameter signature refresh and local
  function-value priority (added `tests/run/mixed_return_tuple_unknown.py`,
  `builtin_name_shadowing.py`, `function_value_param.py`); `Optional[bool]` /
  `Optional[float]` keep the original sentinel boundary; lowering changes are
  gated by `EmissionPolicy.dynamic_values` and `--mode=canonical` preserves the
  legacy serialization shape.
- **Docs**: synced `Optional[int]`/C pointer FFI boundary/22 units/939 cases and
  outdated comments; archived `testing.md` per-round records and
  `dynamic-values.md` historical audit (archive since removed); link check: 686
  links, 0 broken.
- **Verification**: Win64 `--win64` and Linux `--merge` gates all green (Win64
  61.37s; Linux WSL ext4 103.03s; Win64 O0/O2 921/921 ok + 18 skipped (939
  cases), Linux oracle 647 cases all pass, semantic_diff 24 programs 0 failures,
  selfbuild 44.49s).

## [0.953.2.20261225] - 2026-12-25

> This release uses the date-suffixed version `0.953.2.20261225`.

- **Dynamic type protocol**: `object`/`unknown` receivers support dynamic
  dispatch for property getter/setter; `getattr`/`setattr`/`hasattr` and dynamic
  method calls box bool/float return values; dynamic attribute writes can add
  missing fields to slotted classes and keep an explicit `AttributeError` when
  no slot exists.
- **Container semantics and promotion**: fixed silent wrong values caused by
  missed container promotion on local, global, and instance field assignments;
  added recursive promotion for nested list/dict and tuple elements and typed
  list/dict literal conversion; fixed use-after-free from key references not
  retained during string-key dict promotion.
- **Iterators and builtins**: support `zip(strict=True)`, `zip()`, `zip(x)`,
  strict-length error messages and `strict` evaluation order matching CPython;
  fixed generator/async generator cancellation, close, `yield from` cleanup, and
  lost elements during iterator GC trial evaluation.
- **Cross-module and exception paths**: fixed type propagation and dict numeric
  promotion for cross-module functions, inherited methods, and dynamic calls;
  strengthened exception context strings, async cleanup, and coroutine
  lifecycle.
- **Regressions and docs**: added dynamic attribute, container promotion, zip
  small-argument, async cancellation, and generator cleanup regressions; updated
  dynamic attribute support docs.

## [0.953.1] - 2026-12-25

- Fixed repeated inference of annotated instance fields during monolithic
  self-builds; subsequent assignments still follow field declarations.
- Added separate prefixes to two desugaring helpers to avoid collisions with
  same-named functions in lowering and driver stages.
- Float-window reference tests use the current build directory's runtime instead
  of historical build artifacts on the development machine.

## [0.953.0] - 2026-12-19

> **Dynamic `object`/`unknown` domains fully distinguish `None`/`False`/`0`, and
> the project switches to semantic versioning.**

- **Dynamic value representation**: the dynamic domain uses 8-byte canonical
  singleton boxes: `None` is the process-wide immutable `JSONNULL` box, `True`/
  `False` are the unique immutable `JSONBOOL` boxes, and integers (including
  `0`/`1`) remain raw machine words. Identity, equality, truthiness, hashing,
  container keys and membership, JSON, type introspection, and CPython
  alignment; static domains (including `Optional[int]`) keep the existing
  convention. See `docs/reference/dynamic-representation.md`.
- **Compiler/runtime support**: typed list literals and Optional target
  narrowing, generator/coroutine implicit returns, `with` cleanup, exception
  tracebacks, string `translate`, `dict.get` defaults, file config, and JSON
  dynamic values all use canonical boxes; added `dynamic_none_bool_identity.py`
  and other regressions.
- **Documentation cleanup**: archived C++-era Win64 port context and old targets
  per-version records; updated language, compatibility, type narrowing, runtime,
  and roadmap docs (584 links checked, 0 broken).
- **Versioning**: first use of `MAJOR.MINOR.PATCH` and `vX.Y.Z` release tags;
  `0.952` and earlier keep historical version numbers.

> **CHANGELOG rotation**: 0.800-0.952 (153 versions, 1922 lines) were removed
> with the archive cleanup (2026-12-26); this file keeps 0.953 and later; version
> derivation still uses the first `## [0.953.5.20261226]` entry.
