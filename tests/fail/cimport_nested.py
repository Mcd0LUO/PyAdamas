# expect: unsupported: cimport outside module scope
def f() -> None:
    cimport clib


f()
