# CLI Reference

`pyadamas` is the command-line driver for the compiler.

```text
pyadamas <command> [arguments]
```

Run `pyadamas` or `pyadamas --help` for the built-in summary.

## Commands

| Command | Description |
|---|---|
| `build` | Compile and link a program into an executable or object file |
| `run` | Compile, link, and run a program |
| `asm` | Emit canonical assembly |
| `check` | Check compilability and print diagnostics |
| `deps` | Print the module dependency graph (`--json` for JSON) |
| `resolve` | Resolve `pyadamas.toml` and write `pyadamas.lock` |
| `fetch` | Fetch locked packages into the source store |
| `gc` | Garbage-collect unused source store entries |
| `build-batch` | Internal batch compiler protocol used by parallel builds |

### `build`

```bash
pyadamas build [-O0|-O2|-O3] [-c] [--target=<target>] [-o out] [--asan] <src.py>
```

Compiles `<src.py>` and links an executable by default. With `-c`/`--compile`
it emits an object file. `-o` sets the output path.

### `run`

```bash
pyadamas run [-O0|-O2|-O3] [--target=<target>] [--asan] <src.py> [args...]
```

Builds the program into a temporary location, runs it, and forwards `args`.
The temporary executable is removed afterward.

### `asm`

```bash
pyadamas asm [-O0|-O2|-O3] [--target=<target>] [-o out.s] <src.py>
```

Writes canonical assembly to stdout or `-o`.

### `check`

```bash
pyadamas check [-O0|-O2|-O3] <src.py>
```

Runs the frontend and type checker and reports diagnostics without code
generation.

### `deps`

```bash
pyadamas deps --json <src.py>
```

Prints the resolved module dependency graph.

## Options

| Option | Meaning |
|---|---|
| `-O0`, `-O2`, `-O3` | Optimization level (default `-O2`) |
| `--target=<target>` | Target triple: `x86_64-sysv`, `x86_64-win64`, `aarch64-linux` |
| `-o <path>` | Output path |
| `-c`, `--compile` | Compile only (emit an object file) |
| `--locked` | Require `pyadamas.lock` to match the manifest |
| `--offline` | Use only the local source store; never invoke git |
| `--asan` | Build generated code with AddressSanitizer (SysV targets) |
| `--help`, `-h` | Show help |
| `--version`, `-V` | Show version |

Targets are described in [Targets](../reference/targets.md). The default target
is `x86_64-sysv` on Linux and `x86_64-win64` on Windows hosts.

## Environment variables

| Variable | Purpose |
|---|---|
| `PYADAMAS_RT_O` / `PYADAMAS_RT_ASAN_O` | Runtime object path (normal / ASan) |
| `PYADAMAS_AS` / `PYADAMAS_CC` | Assembler / linker command |
| `PYADAMAS_CC_FLAGS` / `PYADAMAS_LINKER` | Extra flags / `ld.lld` linking |
| `PYADAMAS_NO_LLD` | Set to `1` to disable the default direct `ld.lld` fast path and link through `cc` |
| `PYADAMAS_CODEGEN_JOBS` / `PARALLEL_*` | Parallel codegen/parse/lower |
| `PYADAMAS_STDLIB_DIR` | Standard library source directory |
| `PYADAMAS_STORE` / `PYADAMAS_HOME` | Source store location |
| `PYADAMAS_MIRRORS` | Semicolon-separated `file://` mirrors |
| `TMPDIR` | Temporary directory parent |

Package-specific variables and store layout are covered in
[Packages](packages.md).
