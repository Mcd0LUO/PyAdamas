# Packages

PyAdamas has a decentralized package model: any git repository that contains a
valid `pyadamas.toml` at its root can be used as a dependency. There is no
central registry or allow-list.

## Manifest: `pyadamas.toml`

A manifest uses a minimal TOML subset with three tables:

```toml
[package]
name = "myapp"
version = "0.1.0"

[dependencies]
util = { path = "../util" }
mathx = { git = "https://example.com/mathx.git", tag = "v1.2.0" }

[modules]
myutil = "util.py"
```

- `[package]`: `name` and `version` identify the package.
- `[dependencies]`: each dependency is either a local `path` or a `git` URL.
  Git dependencies must pin an exact `tag` or `rev`; branches and version ranges
  are not supported. `git` may also be written as `url`.
- `[modules]`: maps logical module names to `.py` files provided by this package, not dependency aliases.
  Paths must stay inside the package (no `..`), must not override standard
  library modules, and must not collide with another dependency's module names.

Local `path` dependencies are resolved relative to the directory containing the
manifest and are recorded in the lock file as written (not converted to absolute
paths).

## Lock file: `pyadamas.lock`

`pyadamas resolve` walks the dependency graph, fetches the exact git commits,
and writes `pyadamas.lock`. The lock is deterministic: sorted, with no
timestamps or absolute paths. It records each package's path/commit/tree hash,
logical module mappings, and declared dependencies.

Builds in a directory containing `pyadamas.toml` verify the lock against the
manifest and source tree; `--locked` makes this requirement explicit. If the
lock is missing or out of date, the compiler reports an error and suggests
running `pyadamas resolve`.

## Commands

### `resolve`

Reads `pyadamas.toml` (searching the current directory and its parents), fetches
dependencies, and writes `pyadamas.lock`.

### `fetch`

Verifies the lock and fills the content-addressed source store from locked
commits, without compiling.

### `gc`

Garbage-collects unused source store entries.

```bash
pyadamas gc                      # dry-run: list candidates
pyadamas gc --yes                # delete unreachable entries
pyadamas gc --grace-days N       # age threshold in days (default 30)
pyadamas gc --root DIR           # additional project root whose lock is a GC root
```

Roots are the current project lock and any locks under `--root`. The default is
a dry run; nothing is deleted without `--yes`.

## Source store

Fetched sources live in a content-addressed store:

- Default locations, in order: `$PYADAMAS_STORE`,
  `$PYADAMAS_HOME/store/v1`, `$PYADAMAS_CACHE_DIR/store/v1`, or
  `~/.local/share/pyadamas/store/v1`.
- Entries live at `src/sha256/<hh>/<64-hex>/`, are read-only, and contain no
  `.git` directory.
- Writes stage into `store/tmp/<pid>-<seq>/`, verify the tree hash, rename
  atomically, and mark the entry read-only. Existing entries are re-verified on
  every read; tampering is reported as an error.
- Network access happens only during `resolve`/`fetch` (or an uncached build
  without `--offline`).

## Mirrors and offline builds

- `PYADAMAS_MIRRORS` is a semicolon-separated list of mirrors, each a `file://`
  URL (or a plain path). Mirrors are checked before network access and their
  contents are verified with the same tree hash.
- `--offline` (global flag accepted by `build`, `run`, `asm`, `check`, `deps`,
  and `fetch`) uses only the local source store and never invokes git. Missing
  entries produce an error telling you to run `pyadamas fetch` first.
- `--locked` requires the lock file to match the manifest and tree.

## Using packages from code

When a manifest is present, its verified `ModuleMap` overrides local module
search and standard library fallback. A package module is imported by its
logical name:

```python
import myutil
```

See the [language reference](../reference/language.md) for import rules.
