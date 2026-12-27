# cimport_python_syntax.py -- the full cimport chain after .cpya switched to Python syntax
#
# Covers every declaration form after the migration:
#   * cmodule omitted (derived from the cimport name): cstdio / clib / cstructabi do not write cmodule
#   * link(...): clib links m, cstructabi links structabi.c
#   * Constants: NAME: T = literal (inlined at compile time)
#   * class NAME: pass = opaque handle (cstdio's FILE), only usable as ptr[FILE]
#   * class NAME: + annotated valueless assignment = C struct with fields (pair/triple), by-value pass/return
#   * extern def: conventional C symbol = Python name (sqrt/strlen), @extern renames (abs->abs32,
#     isalpha→is_alpha、malloc→malloc_i）
#   * extern var: annotated without value (cvar_i etc.)
#   * Callable[[...], R] = C callback parameter
#   * C varargs: *args (printf)

cimport clib as c
cimport cstdio
cimport cstructabi as abi

# -- constants + extern def (conventional symbols / renames) --
print(c.PI)
print(c.ANSWER, c.SMALL, c.CODE)
print(c.NAME, c.FLAG, c.OFF)
print(c.sqrt(2.0) > 1.41)
print(c.pow(2.0, 10.0))
print(c.strlen("hello"))
print(c.abs32(-5))
print(c.is_alpha(65), c.is_alpha(95))
print(c.getenv("PYADAMAS_NO_SUCH_VAR") is None)

# -- C varargs --
print(c.printf("x=%d\n", 3))

# -- opaque handle (class FILE: pass) + ptr[FILE] --
f = cstdio.tmpfile()
cstdio.fputs("hello", f)
cstdio.fclose(f)
print("tmpfile_ok")

# -- struct with fields: by-value pass/return + callbacks --
p = pair(1.5, 2.5)
q = pair(3.0, 4.0)
r = abi.pair_add(p, q)
print(r.a, r.b)
t = triple(1, 2, 3)
u = abi.triple_sum(t)
print(u.a, u.b, u.c)
print(abi.triple_mix(10, t, 20))


def add(a: int, b: int) -> int:
    return a + b


print(abi.cb_apply(20, 22, add))

# -- extern var (valueless annotation = C name = py name) --
print(abi.cvar_i)
abi.cvar_i = 42
print(abi.cvar_i)
print(abi.cvar_u, abi.cvar_f, abi.cvar_b)

# -- ptr[T] return value + dereference + write-back --
# Allocation is sized to the memset byte count, a full 24: 3 bytes + memset 24 is a real heap overflow;
# plain runs pass (malloc rounds up) but ASan always reports heap-buffer-overflow.
buf = c.malloc_i(24)
c.memset(buf, 0, 24)
buf[0] = 7
print(buf[0])
c.free(buf)

# --- expect ---
# 3.141592653589793
# 42 7 8
# pyadamas True False
# True
# 1024.0
# 5
# 5
# True False
# True
# x=3
# 4
# tmpfile_ok
# 4.5 6.5
# 2 4 6
# 36
# 42
# 1234567890123
# 42
# 4294967295 2.5 True
# 7
