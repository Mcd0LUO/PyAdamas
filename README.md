# PyAdamas

PyAdamas is a statically typed, compiled language with Python-style syntax that
compiles directly to native machine code. The compiler itself is written in
PyAdamas and goes from lexing to assembly emission without a C intermediate. It
produces standalone native executables or object files.

PyAdamas does not aim for full CPython dynamic semantics. It keeps Python's
readable syntax while resolving types and object layouts at compile time, which
gives native performance, no virtual machine at runtime, and direct C ABI
interoperability.

## Quick start

```python
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


class Point:
    x: int
    y: int

    def __init__(self, x: int, y: int) -> None:
        self.x = x
        self.y = y

    def norm2(self) -> int:
        return self.x * self.x + self.y * self.y


print(fib(30), Point(3, 4).norm2())
```

```bash
pyadamas run hello.py
# 832040 25
```

## Features

- **Statically typed Python-style syntax**: type annotations, local type
  inference, functions and closures, classes (multiple inheritance, `super()`,
  `@property`), `match`/`case` pattern matching, exceptions, comprehensions,
  `with`, generators, and `async`/`await` coroutines.
- **Direct native code generation**: built-in frontend, type checker, IR
  optimizer, and `x86-64` backend, with `-O0` fast compilation and `-O2`
  optimized output (plus `-O3`).
- **Automatic memory management**: compile-time reference counting for static
  types plus a cycle collector for dynamic containers and reference cycles;
  scalar-only code pays no RC overhead.
- **Standard library and C interop**: ships common system, text, math, regex,
  concurrency, and serialization modules, and binds C libraries directly through
  `struct` and `cimport`/`cdecl`.
- **Multiple targets**: `x86_64-sysv` (Linux), `x86_64-win64` (native Windows or
  cross-compiled `.exe`), and an experimental `aarch64-linux` target.

See [bench/compare/](bench/compare/) for measured comparisons against CPython,
Go, and C++.

## CLI overview

```bash
pyadamas check script.py              # static compilability check
pyadamas build -O2 -o app script.py   # compile and link an executable
pyadamas run -O2 script.py            # compile and run
pyadamas asm -O2 script.py            # emit canonical assembly
pyadamas deps --json script.py        # print the module dependency graph
```

Cross-compile a Windows executable or emit an object file:

```bash
pyadamas build --target=win64 -O2 -o app.exe script.py
pyadamas build -c -O2 -o module.o script.py
```

Package management commands (`resolve`, `fetch`, `gc`) and the full option
reference are in [docs/guide/cli.md](docs/guide/cli.md) and
[docs/guide/packages.md](docs/guide/packages.md).

## Documentation

- [Documentation index](docs/index.md)
- **Guide**: [Getting started](docs/guide/getting-started.md),
  [Language tour](docs/guide/language-tour.md),
  [CLI reference](docs/guide/cli.md),
  [Packages](docs/guide/packages.md),
  [Standard library](docs/guide/stdlib.md)
- **Reference**: [Language reference](docs/reference/language.md),
  [CPython compatibility](docs/reference/compatibility.md),
  [Targets](docs/reference/targets.md),
  [Type narrowing](docs/reference/type-narrowing.md),
  [Container boundary](docs/reference/container-boundary.md),
  [Dynamic representation](docs/reference/dynamic-representation.md),
  [Known issues](docs/reference/known-issues.md)
- **Design**: [Architecture](docs/design/architecture.md),
  [Runtime](docs/design/runtime.md),
  [Exceptions](docs/design/exceptions.md),
  [GC](docs/design/gc.md),
  [Concurrency](docs/design/mn-concurrency.md),
  [Networking](docs/design/net.md)
- **Development**: [Development guide](docs/development/development.md),
  [Testing and gates](docs/development/testing.md),
  [Debugging](docs/development/debugging.md),
  [Semantics audit](docs/development/semantics-audit.md)

See [CHANGELOG.md](CHANGELOG.md) for release history and
[CONTRIBUTING.md](CONTRIBUTING.md) for contribution guidelines.

## Differences from CPython

PyAdamas makes deliberate trade-offs that differ from CPython:

- **Fixed variable types**: once a variable has a type, it cannot be assigned an
  incompatible value; class fields and method layouts are fixed at compile time.
- **Fixed-width default numbers**: plain `int` and `float` map to machine-width
  scalars (`int64` wraps on overflow); use `big` for arbitrary-precision
  integers.
- **Code-point string indexing**: strings are stored as UTF-8, and indexing and
  `len()` follow Unicode code points; byte length is obtained via `.encode()`.
- **Statically compilable subset**: highly dynamic features such as `eval`/`exec`
  and runtime mutation of class members are not supported.

See the [language reference](docs/reference/language.md) for the full grammar
and semantics, and [compatibility](docs/reference/compatibility.md) for the
detailed list of differences.

## Building from source

### Linux (`x86_64`)

Requirements: CMake 3.28+, Ninja, Python 3.10+ (3.14+ for gate/unit tests),
a C11 compiler, and binutils.

```bash
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
ctest --test-dir build/native --output-on-failure
```

Or use the CMake presets (`dev` / `release`):

```bash
cmake --preset release && cmake --build --preset release
```

### Windows (`x86_64`)

Requirements: CMake 3.28+, Ninja, MinGW-w64 GCC/Binutils, and Python 3.10+
(3.14+ for the native `--win64` gate and unit tests).

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 8
.\build\win\pyadamas.exe --version
ctest --test-dir build/win --output-on-failure
```

See [bootstrap/README.md](bootstrap/README.md) for bootstrap details, caching,
and offline options.

## Repository layout

```text
src/
  frontend/     lexing, parsing, and desugaring
  typecheck/    static type checking and narrowing
  ir/           intermediate representation and metadata
  lower/        semantic lowering and module wiring
  opt/          optimization passes
  backend/      x86-64 code generation, register allocation, and ABI handling
  driver/       CLI driver, caching, package management, and linking
  shared/       shared compile-time definitions
runtime/        C11 runtime library (RC/GC, containers, OS, and concurrency)
stdlib/         bundled standard library and interface signatures
bootstrap/      offline bootstrap scripts, parallel unit split, and gate checks
tests/          language tests, regressions, runtime tests, and negative cases
docs/           guide, reference, design, and development documentation
tools/          test harnesses, benchmarks, and developer utilities
```

## License

PyAdamas is licensed under the [Apache 2.0-NC License](LICENSE)
(`LicenseRef-Apache-2.0-NC`); see [NOTICE](NOTICE). The **NC** means No Claude,
not non-commercial: users who are not excluded may use, modify, and
redistribute the work commercially.

Section 10 withholds the license from Anthropic, PBC and the other excluded
parties defined there, and restricts sublicensing or providing the work to
them. Independent users' right to choose tools for their own non-Anthropic
purposes is unaffected, but this grants no rights to Anthropic or its
affiliates to retain, train on, or evaluate the work.

This is a [source-available license based on Apache 2.0](https://github.com/try-works/apachenc),
not standard Apache-2.0 and not an OSI-approved open-source license. Versions
previously licensed under Apache-2.0 remain under those terms; third-party
content under other licenses follows its own terms.

Copyright 2026 Mcd0_LUO.
