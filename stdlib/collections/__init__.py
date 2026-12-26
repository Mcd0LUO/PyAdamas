"""Host package that makes collections.abc importable in pyadamas.

The usable collections module is a compile-time builtin (Counter, deque,
defaultdict, OrderedDict): `import collections` binds that builtin and never
loads this package. This package exists only so that
`from collections.abc import ...` resolves to the submodule.
"""
