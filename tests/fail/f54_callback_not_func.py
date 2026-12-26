# expect: unsupported: cimport c.qsort argument 4: callback expects a function, got int
cimport clib as c

c.qsort(None, 0, 8, 1)
