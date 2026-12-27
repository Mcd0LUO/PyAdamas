# Path normalization.
#
# CPython normalizes when constructing `Path(...)` as PurePosixPath: collapses repeated '/', drops '.' components,
# strips trailing '/', but **does not resolve** '..'. PyAdamas used to store the raw string -- `Path('a//b')`
# printed `a//b`, a silent deviation that ran but printed wrong.
#
# Also `Path('a') / '/b'` used to give `a/b` (CPython gives `/b`: an absolute right side replaces).
from pathlib import Path

print(Path('a//b'))
print(Path('a/./b'))
print(Path('a/'))
print(Path('.'))
print(Path('/'))
print(Path(''))

# '..' is not resolved
print(Path('/a/../b'))
print(Path('a/../../b'))

# Joining
print(Path('a') / 'b')
print(Path('a') / '/b')
print(str(Path('a') / 'b' / 'c'))

# Attributes still work
print(Path('/a/b').name, Path('/a/b').parent)
print(Path('x.txt').suffix, Path('x.txt').stem)

# --- expect ---
# a/b
# a/b
# a
# .
# /
# .
# /a/../b
# a/../../b
# a/b
# /b
# a/b/c
# b /a
# .txt x
