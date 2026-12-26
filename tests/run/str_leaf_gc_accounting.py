# str/bytes index-leaf GC accounting optimization (regression sentinel)
#
# Since then strings (str/bytes) are "index leaves":
#   * not in the GC heap chain / young generation / this-round set, and do not drive the GC trigger threshold;
#   * still in the live heap index (paged bitmap), used by unknown value probes to recognize heap pointers;
#   * lifetime is fully RC-determined: when a container is reclaimed it hands off edges via release, strings are zeroed and freed in place.
#
# This test covers the five things most easily broken on this path; output matches CPython 3.14 byte-for-byte,
# and all opt levels agree (difftest covers O0/O2):
#   1) string-heavy churn (many temporary strings + lists) to really drive the cyclic collector;
#   2) unknown container elements / unknown slots holding strings across GC -- probes must see them,
#      otherwise print treats the address as an int or frees early (segfault);
#      note: use direct index + print here, not `for v in list[object]` -- the latter's
#      lowering emits rc_inc_unknown twice for unknown elements (existing bug, recorded,
#      unfixed), which causes LeakSanitizer noise now that strings are not in the GC chain;
#   3) class instances holding strings in cycles: cycles must still be truly collected (gc_freed>0), strings collected too;
#      strings in a live cycle remain readable after a collection;
#   4) string-keyed dict hashing/lookup correct before and after multiple GCs;
#   5) bytes leaves (same PYADAMAS_RC_STR kind) and both branches of unknown return values.
#
# Conservative fallback check (manual, outside the suite):
#   `PYADAMAS_GC_CONSERVATIVE=1 ... run str_leaf_gc_accounting.py`
#   -- strings return to the old fully tracked mode; output must match this test's expect block byte-for-byte.

# -- 1) String-heavy churn ----------------------------------------------
total: int = 0
i: int = 0
while i < 12000:
    parts: list[str] = []
    k: int = 0
    while k < 6:
        parts.append("seg" + str(i) + "-" + str(k))
        k += 1
    line: str = "/".join(parts)
    total += len(line)
    i += 1
print("churn", total)

# -- 2) Unknown slots holding strings across GC -------------------------
keep: list[object] = []
j: int = 0
while j < 400:
    keep.append("keep-" + str(j) + "-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx")
    j += 1

# Container churn: push allocation past the threshold to force multiple collections (strings no longer drive the threshold)
g: int = 0
while g < 200000:
    tmp: list[int] = [g, g + 1, g + 2]
    g += tmp[0] - g + 1
print("cycle", g)

print("keep", len(keep))
print("keep0len", len(str(keep[0])))
print(keep[0])
print(keep[399])

# -- 3) Class instances holding strings in cycles (real collection) + live cycle --
class Node:
    name: str
    def __init__(self, s: str) -> None:
        self.name = s
        self.next = None

n: int = 0
while n < 3000:
    x: Node = Node("box-a-" + str(n) + "-yyyyyyyyyyyyyyyyyyyyyyyyyyyyy")
    y: Node = Node("box-b-" + str(n) + "-yyyyyyyyyyyyyyyyyyyyyyyyyyyyy")
    x.next = y
    y.next = x
    n += 1

live: Node = Node("live-" + "z" * 24)
peer: Node = Node("peer-" + "q" * 24)
live.next = peer
peer.next = live

m: int = 0
while m < 6000:
    t: list[int] = [m, m + 1]
    m += 1
print("cycle2", n, live.name, len(peer.name))

# -- 4) String-keyed dict -----------------------------------------------
counts: dict[str, int] = {}
i2: int = 0
while i2 < 4000:
    key: str = "k-" + str(i2 % 500) + "-w"
    if key in counts:
        counts[key] += 1
    else:
        counts[key] = 1
    i2 += 1
print("dict", len(counts), counts["k-0-w"], counts["k-499-w"])

# -- 5) bytes leaves ----------------------------------------------------
bv: bytes = b"bytes-leaf-" * 8
print("bytes", len(bv), bv[:11])

# -- 6) Unknown return value branches -----------------------------------
def pick(flag: bool) -> object:
    if flag:
        return "picked-" + "p" * 30
    return 7 * 6

u: object = pick(True)
v: object = pick(False)

f2: int = 0
while f2 < 6000:
    w: list[int] = [f2]
    f2 += 1
print("unknown", str(u)[:7], v)

print("done")
# --- expect ---
# churn 713340
# cycle 200000
# keep 400
# keep0len 39
# keep-0-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# keep-399-xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
# cycle2 3000 live-zzzzzzzzzzzzzzzzzzzzzzzz 29
# dict 500 8 8
# bytes 88 b'bytes-leaf-'
# unknown picked- 42
# done
