# tests/compiler/io_cases - runtime I/O subset e2e cases

Each `.py` file is valid PyAdamas source. The harness
[`tools/selfhost_io_e2e.sh`](../../../tools/selfhost_io_e2e.sh) compiles it with
the self-hosted `pa_compiler` native backend, links it with `cc` against the
stage0 `rt.o`, runs it, and compares stdout and exit code byte-for-byte with
CPython 3.

Run:

    bash tools/selfhost_io_e2e.sh <build-dir>/pyadamas

The script also needs `cc`, `python3`, `awk`, and an `rt.o` next to the compiler
(or `SELFHOST_E2E_RT_O` pointing to it).

* Optional same-name `.args` file: one argument per line (cases create their own
  input files and do not depend on repository data).
* Per-case checks: two emissions of `.s` are byte-identical; `--mode=auto`
  output matches canonical when accepted and native when rejected, and its run
  matches CPython; `--mode=canonical` accepted cases match stage0 `ir -O0` and
  `asm -O0` and run equal to CPython, rejected cases fail closed (exit code 2,
  no output artifacts); stage0 `build -O0` run equals CPython.
* Negative cases are in `../io_neg_cases/`; semantic conventions and known gaps
  are in [docs/reference/compatibility.md](../../../docs/reference/compatibility.md).
