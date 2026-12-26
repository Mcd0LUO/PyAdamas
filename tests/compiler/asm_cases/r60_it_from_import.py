# from itertools import native members (bound globals + direct rt calls at call sites).
from itertools import chain, permutations, islice

def f() -> None:
    a: list[int] = [1, 2, 3]
    b: list[int] = list(chain(a, a))
    print(len(b), b[0], b[5])
    p: list[tuple[int, ...]] = list(permutations(a, 2))
    print(len(p), p[0][0], p[0][1])
    s: list[int] = list(islice(a, 1, 3))
    print(len(s), s[0])

f()

# --- expect ---
# 6 1 3
# 6 1 2
# 2 2
