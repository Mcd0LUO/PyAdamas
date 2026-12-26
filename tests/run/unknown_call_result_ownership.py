# 262_unknown_call_own -- unknown call result ownership (leak fix)
#
# Ownership hole present in baseline: when a user call returns object (unknown), callee keeps a reference for caller
# per emit_return contract, but lowering def_heap only registers temporaries for statically heap-typed
# results -- when unknown result is consumed directly (print/arithmetic/compare) that reference
# is never released (j12 str 104B, m5 float box 72B, print(object call) 144B/2obj).
# Fix: def_heap adds push_temp_unknown for Call/CallDirect/VCall* unknown results
# (runtime probe confirms heapness before push, ints safe); inc/temp_unknown probe and dec_unknown
# unified as pa_unknown_is_heap (exact-RC mode leaf symmetric).
# Coverage: direct print (inline/non-inline recursion), arithmetic/compare/unary neg consumption, local slot relay,
# return f() propagation, container append, two calls in one statement, identity passthrough int/str/float,
# per-iteration loop cleanup. ASan detect_leaks=1 pins no leaks.
# All compared with CPython first then pinned in expect; O0/O1/O2 output identical.
def fbox(x: float) -> object:
    if x > 100.0:
        return fbox(x - 1.0)
    return x * 2.0
def fstr(s: str) -> object:
    return s.lower()
def fid(x: object) -> object:
    return x
print(fbox(1.5))
print(fstr("ABC"))
print(fbox(2.5) + 1)
print(fbox(1.0) * 2)
print(-fbox(0.5))
print(fbox(3.0) == 6.0)
def g():
    v: object = fbox(1.5)
    print(v)
    w: object = fstr("XY")
    print(w + "!")
g()
def outer() -> object:
    return fbox(4.0)
print(outer())
xs: list[object] = []
xs.append(fbox(0.25))
xs.append(fstr("Q"))
print(xs)
print(fbox(1.0) + fbox(2.0))
print(fid(7))
print(fid("s"))
print(fid(2.5))
i: int = 0
total: object = 0
while i < 5:
    total = fbox(i + 0.5)
    i = i + 1
print(total)
# --- expect ---
# 3.0
# abc
# 6.0
# 4.0
# -1.0
# True
# 3.0
# xy!
# 8.0
# [0.5, 'q']
# 6.0
# 7
# s
# 2.5
# 9.0
