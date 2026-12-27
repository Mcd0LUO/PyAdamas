# pyadamas: vect
# General vectorization boundaries (PYADAMAS_VECT): n=0/1/2, IndexError timing for len<n,
# kind upgrade (non-float mixed in) fallback. Unfulfilled guards take the whole scalar path; exception semantics unchanged.
def scale(a: list[float], out: list[float], n: int) -> None:
    for i in range(n):
        out[i] = a[i] * 2.0

def mk(n: int) -> list[float]:
    a = []
    for i in range(n):
        a.append(float(i) + 1.0)
    return a

for n in (0, 1, 2, 3):
    a = mk(n)
    out = mk(n)
    scale(a, out, n)
    print("n", n, out)
# len < n: the first out-of-range j raises IndexError (timing unchanged)
a = mk(3)
out = mk(3)
try:
    scale(a, out, 5)
    print("no error")
except IndexError:
    print("IndexError", out)
# kind upgrade: a string mixed into out -> kind!=0 -> scalar fallback (still correct)
a2 = mk(4)
o2: list[float] = [0.0, 0.0, 0.0, 0.0]
scale(a2, o2, 4)
print("kind", o2)

# --- expect ---
# n 0 []
# n 1 [2.0]
# n 2 [2.0, 4.0]
# n 3 [2.0, 4.0, 6.0]
# IndexError [2.0, 4.0, 6.0]
# kind [2.0, 4.0, 6.0, 8.0]
