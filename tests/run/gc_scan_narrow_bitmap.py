# Narrowed GC temp-area scan (tech debt #1): many non-pointer locals + unknown borrowed references.
#
# This frame contains all of:
#   - a run of int/float/bool temporaries: never hold heap pointers, not a single byte scanned after narrowing;
#   - unknown borrowed reference v: only conservative scanning can keep it alive, the bitmap must cover it;
#   - an integer from id() that happens to equal a heap address: full scanning treats it as a root, pinning a whole garbage
#     cycle on the heap (false retention); after narrowing these words are no longer scanned.
# Continuous allocation in a loop triggers multiple minor / major GCs. Output is byte-identical to before narrowing.
#
# Measured false retention (PYADAMAS_GC_STATS=1): before narrowing 86 objects / 7568 bytes lived only under
# conservative roots; after narrowing 0.
# Fallback: PYADAMAS_GC_CONSERVATIVE=1 reverts to full-range scanning; output must still be identical.

class Node:
    name: str
    def __init__(self, s: str) -> None:
        self.name = s
        self.next = None


def cycle_addr() -> int:
    # Build a small cycle whose only references are internal, and return one node's machine address (the raw
    # machine word from id). After the function returns the cycle has only internal edges and is a valid GC target.
    a = Node("a")
    b = Node("b")
    a.next = b
    b.next = a
    return id(a)


def churn(n: int) -> int:
    i: int = 0
    total: int = 0
    while i < n:
        junk = [i, i + 1, i + 2]
        total = total + len(junk)
        i = i + 1
    return total


def mixed(flag: int, n: int) -> int:
    box = {}
    if flag > 0:
        box["k"] = "abc"
    else:
        box["k"] = 7
    v = box["k"]              # borrowed unknown reference, must survive across GC
    # The whole run below is scalar temporaries: after narrowing they are excluded from temp-area scanning.
    p: int = 3
    q: int = p * 7 - 2
    r: float = 1.25
    t: float = r * 3.5 + 0.5
    b1: bool = (q % 5) == 0
    b2: bool = (q % 3) == 0
    u: int = p ^ q
    # Two address integers live in the temp area across GC points during churn (id values do not affect output).
    addr = cycle_addr() + (churn(n) + cycle_addr())
    total: int = 0
    if b1:
        total = total + 1
    if b2:
        total = total + 2
    if u > 0:
        total = total + (u & 255)
    if t > 2.0:
        total = total + 4
    if v == "abc":
        total = total + 100
    elif v == 7:
        total = total + 200
    if addr > 0:
        total = total + 8
    return total


acc: int = 0
i: int = 0
while i < 30:
    acc = acc + mixed(i % 2, 50000)
    i = i + 1
print(acc)

# --- expect ---
# 5340
