# Getting Started

This guide walks through obtaining a PyAdamas compiler and compiling your first
program.

## Using a release

Prebuilt archives for Linux (`x86_64`) and Windows (`x86_64`) are published on
the GitHub Releases page. Extract the archive and put `pyadamas` (or
`pyadamas.exe`) on your `PATH`.

## Building from source

### Linux (`x86_64`)

Requirements: CMake 3.28+, Ninja, Python 3.10+ (3.14+ for gate and unit tests), a
C11 compiler, and binutils.

```bash
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
ctest --test-dir build/native --output-on-failure
```

The bootstrap script downloads the locked compiler seed on demand (it is cached
under `$PYADAMAS_SEED_CACHE` or the user cache directory), verifies its SHA-256,
and builds the native compiler from the seed. See
[bootstrap/README.md](../../bootstrap/README.md) for offline builds, mirrors,
and cache options.

### Windows (`x86_64`)

Requirements: CMake 3.28+, Ninja, MinGW-w64 GCC/Binutils, and Python 3.10+
(3.14+ for the native `--win64` gate and unit tests).

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 8
.\build\win\pyadamas.exe --version
ctest --test-dir build/win --output-on-failure
```

## Your first program

Create `hello.py`:

```python
def fib(n: int) -> int:
    if n < 2:
        return n
    return fib(n - 1) + fib(n - 2)


print("fib(30) =", fib(30))
```

Check it, compile it, and run it:

```bash
pyadamas check hello.py              # static check
pyadamas build -O2 -o hello hello.py # build a native executable
./hello                              # 832040
pyadamas run hello.py                # compile and run in one step
```

The default optimization level is `-O2`. Use `-O0` for the fastest compile time
while developing, or `-O3` for the most aggressive optimization.

## Typical workflow

```bash
pyadamas check script.py              # static diagnostics only
pyadamas run -O2 script.py            # compile, link, and run
pyadamas build -O2 -o app script.py   # produce a standalone binary
pyadamas asm -O2 script.py            # inspect emitted assembly
pyadamas deps --json script.py        # inspect the module dependency graph
```

To target Windows from another platform or emit an object file:

```bash
pyadamas build --target=win64 -O2 -o app.exe script.py
pyadamas build -c -O2 -o module.o script.py
```

## Next steps

- [Language tour](language-tour.md): syntax and features with examples.
- [CLI reference](cli.md): all commands, options, and environment variables.
- [Language reference](../reference/language.md): the complete specification.
- [Development guide](../development/development.md): working on the compiler
  itself.
