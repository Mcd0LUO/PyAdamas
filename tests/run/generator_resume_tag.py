# Generator resume vreg tags + send boxing
#
# Unknown vregs in generator/coroutine resume functions use parallel tags (named slots live in the heap frame,
# with no parallel tag source, loads still fall back to UNK). Two root causes of the earlier whole-function tag ban are fixed:
#   1) tag area zeroing moved to the g.entry block head -- every resume passes it, so garbage tags do not survive
#      across resumes (the root cause of earlier 118/124/128/133 SIGSEGVs);
#   2) GenSent writes UNK (no tag source at the send boundary).
# Companion: send/throw values are boxed into the unknown domain (float raw bit patterns used to be read by gen.sent as
# integers); consumed in the synchronous resume, the caller's temporary copy suffices.
# Coverage: gated generators (unknown+unknown arithmetic not rewritten by the lowerer), for-gen/list(gen)/
# next/send consumption, str-accumulating generators, send int/float boxing, close.
# All compared with CPython before pinning expect; O0/O1/O2 output matches; ASan detect_leaks=1 clean.
def gen(xs: list[object]):
    s: object = 0
    for x in xs:
        s = s + x
        yield s
xs: list[object] = [1.5, 2, 3.5]
for v in gen(xs):
    print(v)
def gen2(n: int):
    s: object = 0
    i: int = 0
    while i < n:
        s = s + i
        i = i + 1
        yield s
print(list(gen2(4)))
g = gen2(3)
print(next(g))
print(g.send(10))
print(next(g))

def gen3(ys: list[object]):
    s: object = ""
    for y in ys:
        s = s + y
        yield s
for w in gen3(["a", "b", "c"]):
    print(w)
def acc():
    s: object = 0
    while True:
        x: object = yield s
        s = s + x
g = acc()
print(next(g))
print(g.send(5))
print(g.send(2.5))
print(g.send(2))
g.close()
# --- expect ---
# 1.5
# 3.5
# 7.0
# [0, 1, 3, 6]
# 0
# 1
# 3
# a
# ab
# abc
# 0
# 5
# 7.5
# 9.5
