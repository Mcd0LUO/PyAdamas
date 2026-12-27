# Fallback switch does not change semantics: PYADAMAS_GC_CONSERVATIVE=1 must fall back fully to whole-segment conservative
# scanning, and this program's output must be byte-identical. How to verify (see docs/design/runtime.md):
#   ./build/zgc/pyadamas run --rebuild -o /tmp/161 tests/run/gc_conservative_equiv.py
#   /tmp/161                            and
#   PYADAMAS_GC_CONSERVATIVE=1 /tmp/161 matches
# Covers: unknown borrowed refs across GC, cycle garbage sweep, container churn, multiple minor/major rounds.

class Node:
    name: str
    def __init__(self, s: str) -> None:
        self.name = s
        self.next = None


def make_ring(n: int) -> int:
    first = Node("r0")
    cur = first
    i: int = 1
    while i < n:
        nxt = Node("r" + str(i))
        cur.next = nxt
        cur = nxt
        i = i + 1
    cur.next = first     # Cycle: RC cannot free it, only the collector sweeps it
    return len(first.name)


def churn(flag: int, n: int) -> int:
    d = {}
    if flag > 0:
        d["k"] = list(range(16))
    else:
        d["k"] = "payload"
    v = d["k"]           # Borrowed unknown reference surviving across GC
    total: int = 0
    i: int = 0
    while i < n:
        junk = [i, str(i), i + 0.5]
        if v == "payload":
            total = total + 1
        elif len(v) == 16:
            total = total + 2
        i = i + 1
    return total


acc: int = 0
i: int = 0
while i < 30:
    acc = acc + make_ring(200)
    acc = acc + churn(i % 2, 20000)
    i = i + 1
print(acc)

# --- expect ---
# 900060
