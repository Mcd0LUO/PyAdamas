# path-like protocol: Path can be used as str, and a Path pointer must **not** be read as a string.
#
# Defect 1 (crash): `Path('/a').joinpath(Path('b'))` -> **SIGSEGV (exit 139)**.
#   pysig declares `other` as `object` (unknown); lowering `coerce(arg, unknown, str)`
#   passes unknown->str **straight through**, so the Path pointer is read as PyAdamasStr* length/data
#   -> out of bounds. relative_to(Path) same cause.
#
# Defect 2 (compile failure): `open(Path(...))` / `os.path.exists(Path(...))` all
#   report "expects 'str', got 'pathlib.Path'" -- the most basic pathlib usage
#   (CPython open/os.path go through os.fspath).
#
# Fix:
#   1) `assignable(str, Path)` = true (path-like protocol, join.h);
#   2) `coerce` adds an actual **Path->str conversion** (via pa_path_str) -- widening assignable
#      without conversion causes defect 1's segfault;
#   3) joinpath/relative_to `object` params use runtime probe `pa_any_path_str`
#      (str as-is / Path takes internal string / other TypeError);
#   4) both gates of open() (typecheck + lowering) accept Path and convert to str.

from pathlib import Path
from os.path import exists, isdir, join, basename

p = Path('/tmp')
print(exists(p))
print(isdir(p))
print(join(p, 'x'))

q = Path('/a')
print(q.joinpath(Path('b')))
print(q.joinpath('b'))
print(str(q.joinpath('b')))
print(Path('/a/b.txt').relative_to(Path('/a')))
print(basename(Path('/x/y.txt')))

# open accepts Path (write + read)
f = open(Path('/tmp/pya_pathlike_test.txt'), 'w')
f.write('hi')
f.close()
print(open(Path('/tmp/pya_pathlike_test.txt')).read())

# Runtime probe type error must be a **catchable TypeError**, not a segfault.
# (Message differs from CPython's `argument should be a str or an os.PathLike object...`
#   -- we only state the core fact; this asserts "catchable", not verbatim match.)
try:
    q.joinpath(123)
except TypeError as e:
    print('TypeError:', e)

# --- expect ---
# True
# True
# /tmp/x
# /a/b
# /a/b
# /a/b
# b.txt
# y.txt
# hi
# TypeError: expected str or Path object
