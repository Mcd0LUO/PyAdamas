# append fill idiom: heap element generalization.
# while i < n: xs.append(const/name); i += 1, xs static list[str]/list[bytes]/
# object list -> single pa_list_fill (heap 1): bulk grow + add n to refcount once + element
# bulk write + publish len last (GC never sees "len grown, elements unwritten").
#
# Covers: str/bytes constants, invariant names, object lists, list[list], tuple elements,
# append after existing elements, AVX2 tail length, zero iterations skip body, i == n at end, aliases,
# object identity (same object n times; per-iteration new object expressions must not match), untyped alias
# container upgraded to kind2 (with bitmap) then filled, refcounts (after original name
# is rewritten list still holds objects), global list, GC stress (fill + heavy allocation afterwards).


class Item:
    def __init__(self, v: int) -> None:
        self.v = v

    def val(self) -> int:
        return self.v


def build_const(n: int) -> list[str]:
    xs: list[str] = []
    i = 0
    while i < n:
        xs.append("ab")
        i = i + 1
    return xs


def build_invariant(n: int, s: str) -> list[str]:
    ys: list[str] = []
    i = 0
    while i < n:
        ys.append(s)
        i += 1
    return ys


def build_bytes(n: int) -> list[bytes]:
    bs: list[bytes] = []
    i = 0
    while i < n:
        bs.append(b"xy")
        i = i + 1
    return bs


def build_objs(n: int, it: Item) -> list[Item]:
    os: list[Item] = []
    i = 0
    while i < n:
        os.append(it)
        i += 1
    return os


def list_of_lists(n: int) -> int:
    row: list[int] = [1, 2, 3]
    rows: list[list[int]] = []
    i = 0
    while i < n:
        rows.append(row)
        i += 1
    row.append(4)  # alias visible: rows holds the same list
    total = 0
    k = 0
    while k < len(rows):
        total = total + len(rows[k])
        k += 1
    return total


def list_of_tuples(n: int) -> int:
    t = (7, 8)
    ts: list[tuple[int, int]] = []
    i = 0
    while i < n:
        ts.append(t)
        i += 1
    total = 0
    k = 0
    while k < len(ts):
        total = total + ts[k][0] + ts[k][1]
        k += 1
    return total


def preexisting(n: int) -> list[str]:
    xs: list[str] = ["q", "r"]
    i = 0
    while i < n:
        xs.append("z")
        i += 1
    return xs


# zero iterations: when i0 > N body never runs; bulk version must be a no-op for n<=0.
def zero_iter(n: int) -> int:
    xs: list[str] = []
    s = "never"
    i = 5
    while i < n:
        xs.append(s)
        i = i + 1
    return len(xs) + i


# after the loop i must equal n.
def after_loop(n: int) -> int:
    xs: list[str] = []
    i = 0
    while i < n:
        xs.append("x")
        i += 1
    return i + len(xs)


# no match: value depends on loop variable -> per-element append.
def dep_loop(n: int) -> int:
    xs: list[str] = []
    i = 0
    while i < n:
        xs.append("v" + str(i))
        i = i + 1
    return len(xs) + len(xs[0]) + len(xs[n - 1])


def _first_is_second(xs: list[str]) -> int:
    if len(xs) < 2:
        return 0
    if xs[0] is xs[1]:
        return 1
    return 0


# no match: value independent of i but new object each iteration (a + b concat) -> distinct identities.
def concat_distinct(n: int) -> int:
    a = "ab"
    b = "cd"
    xs: list[str] = []
    i = 0
    while i < n:
        xs.append(a + b)
        i = i + 1
    return len(xs) + _first_is_second(xs)


# refcount: after original name rewritten, list's n refs must still hold the objects.
def hold_after_rebind(n: int) -> str:
    xs: list[str] = []
    s = "keep-" + str(n)
    i = 0
    while i < n:
        xs.append(s)
        i += 1
    s = "other"
    return xs[0] + "/" + xs[n - 1] + "/" + str(len(xs))


# object: after original name rewritten only the list's n refs remain.
def objs_hold(n: int) -> int:
    os: list[Item] = []
    it = Item(n)
    i = 0
    while i < n:
        os.append(it)
        i += 1
    it = Item(0)
    total = 0
    k = 0
    while k < len(os):
        total = total + os[k].val()
        k += 1
    return total + len(os)


# untyped alias write upgrades container to kind2 (with bitmap) at runtime, then two heap fills.
# setup: untyped empty table gets 1.5 first (runtime kind4) then str (kind2 + bitmap),
# same object bound to static list[str] then filled -- covers kind2 bitmap maintenance on fast path.
def kind2_bits(n: int) -> int:
    keys = []
    keys.append(1.5)
    keys.append("s")
    xs: list[str] = keys
    i = 0
    while i < n:
        xs.append("h")
        i += 1
    i = 0
    while i < n:
        xs.append("g")
        i += 1
    print("kind2bits", len(keys), keys[0], keys[1], keys[2], keys[n + 1], keys[2 * n + 1])
    return len(keys)


# heap fill of a global list.
GPARTS: list[str] = []


def fill_global(n: int) -> int:
    global GPARTS
    i = 0
    while i < n:
        GPARTS.append("glob")
        i += 1
    return len(GPARTS)


# heap fill into a function parameter (caller passes empty list).
def fill_param(xs: list[str], n: int) -> int:
    i = 0
    while i < n:
        xs.append("p")
        i += 1
    return len(xs)


# GC stress: big fill first (same object n refs), then heavy allocation to force GC;
# list refs must keep object alive, contents/len unchanged.
def gc_stress(n: int) -> int:
    s = "payload-" + str(n)
    xs: list[str] = []
    i = 0
    while i < n:
        xs.append(s)
        i += 1
    churn: list[str] = []
    k = 0
    while k < 4000:
        churn.append("churn-" + str(k))
        k += 1
    return len(xs) + len(churn) + len(xs[0]) + len(xs[n - 1])


# two lists filled with the same name: refcounts must be tracked separately.
def two_lists(n: int) -> int:
    s = "shared-" + str(n)
    a: list[str] = []
    b: list[str] = []
    i = 0
    while i < n:
        a.append(s)
        i += 1
    j = 0
    while j < n:
        b.append(s)
        j += 1
    return len(a) + len(b) + len(a[0]) + len(b[n - 1])


print("const", len(build_const(5003)), build_const(5003)[0], build_const(5003)[5002])
s1 = "inv-" + str(9)
iv = build_invariant(7, s1)
print("inv", len(iv), iv[0], iv[6], iv[0] is iv[6], iv[0] is s1)
bs = build_bytes(5)
print("bytes", len(bs), bs[0], bs[4], bs[0] is bs[4])
it = Item(42)
os = build_objs(6, it)
print("objs", len(os), os[0].val(), os[5].val(), os[0] is os[5])
print("lol", list_of_lists(9))
print("lot", list_of_tuples(5))
p = preexisting(4)
print("pre", len(p), p[0], p[1], p[2], p[5])
print("zero", zero_iter(3))
print("after", after_loop(40))
print("dep", dep_loop(6))
print("concat", concat_distinct(8))
print("rebind", hold_after_rebind(9))
print("objhold", objs_hold(11))
kind2r = kind2_bits(5)
print("kind2", kind2r)
print("global", fill_global(12), len(GPARTS), GPARTS[0], GPARTS[11])
print("param", fill_param([], 6))
print("gc", gc_stress(200000))
print("two", two_lists(13))

# AVX2 tail boundaries: heap element length/contents for 0..65 and 5003.
for n in [0, 1, 2, 3, 4, 5, 7, 8, 9, 16, 31, 32, 33, 35, 63, 64, 65]:
    zs = build_const(n)
    print("tail", n, len(zs), zs[n - 1] if n > 0 else "-")

# --- expect ---
# const 5003 ab ab
# inv 7 inv-9 inv-9 True True
# bytes 5 b'xy' b'xy' True
# objs 6 42 42 True
# lol 36
# lot 75
# pre 6 q r z z
# zero 5
# after 80
# dep 10
# concat 8
# rebind keep-9/keep-9/9
# objhold 132
# kind2bits 12 1.5 s h h g
# kind2 12
# global 12 12 glob glob
# param 6
# gc 204028
# two 44
# tail 0 0 -
# tail 1 1 ab
# tail 2 2 ab
# tail 3 3 ab
# tail 4 4 ab
# tail 5 5 ab
# tail 7 7 ab
# tail 8 8 ab
# tail 9 9 ab
# tail 16 16 ab
# tail 31 31 ab
# tail 32 32 ab
# tail 33 33 ab
# tail 35 35 ab
# tail 63 63 ab
# tail 64 64 ab
# tail 65 65 ab
