# 331_type_tags_rc -- P2: RC correctness of unknown slots/containers under type tags
# pyadamas: type-tags
#
# Covers: heap-element containers (tuple/set/bytes), scalar-element containers (bool/None/float/int)
# each getting a fixed kind (avoiding the old 0.339 gap 'kind1->kind2 mid-way to mixed without building the bitmap -> untracked
# tuple misses dec', see also the report boundary), unknown slots repeatedly rewritten with different types (each round
# inc new value / dec old value), same-module direct calls with tagged parameters and returns (tuple/set/bytes
# through unknown no longer degrade to pointers/0). ASan detect_leaks=1 pin: no leaks, no UAF.
def take(x: object) -> object:
    return x

def main() -> None:
    heapy: list[object] = []
    scalars: list[object] = []
    i: int = 0
    while i < 200:
        heapy.append((i, i + 1))
        heapy.append({i})
        heapy.append(b"xy")
        scalars.append(True)
        scalars.append(None)
        scalars.append(2.5)
        scalars.append(i)
        i += 1
    print(len(heapy), len(scalars))
    t: object = None
    t = (1, 2)
    t = {3}
    t = b"z"
    t = True
    t = 1
    t = 2.5
    t = "s"
    t = [1, 2]
    print(repr(t))
    u: object = take((7, 8))
    print(repr(u))
    v: object = take({9})
    print(repr(v))
    w: object = take(b"q")
    print(repr(w))

main()
# --- expect ---
# 600 800
# [1, 2]
# (7, 8)
# {9}
# b'q'
