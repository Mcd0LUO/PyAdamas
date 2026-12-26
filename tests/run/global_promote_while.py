# promote_globals_in_loops: global promotion in while loops (fixes false rejection of "exactly one body->exit edge").
#
# The old criterion only counted body->exit edges, but while/for exit edges are on the header (body only loops back to
# header), so exits != 1 and all while-loop global promotions were rejected. After the fix: exit edges =
# header->exit + body->exit totals exactly 1; exit is only entered from inside the loop; body cannot be entered directly from outside
# the loop; no calls inside the loop; non-entry functions also require no throwable instructions in the loop;
# functions with EH markers are skipped entirely.

gcount = 0
gi = 0
gtouch = 3


def bump() -> None:
    # A call inside the loop can mutate globals: must conservatively not promote.
    global gcount
    gcount = gcount + 10


def loop_while_global(n: int) -> int:
    # No calls, no throwable instructions, single exit -> promote to a slot and write back at exit.
    global gcount
    global gi
    gcount = 0
    gi = 0
    while gi < n:
        gcount = gcount + 1
        gi = gi + 1
    return gcount


def loop_with_call(n: int) -> int:
    # Call in the loop body: if inlined it becomes a direct global write (promotion still correct); if not inlined
    # the has_call criterion conservatively rejects promotion (see loop_with_rtcall below).
    global gcount
    gcount = 0
    i = 0
    while i < n:
        bump()
        i = i + 1
    return gcount


class Counter:
    def bump(self) -> None:
        global gcount
        gcount = gcount + 1


def loop_with_vcall(n: int) -> int:
    # Dynamic method call: after devirt+inlining promotion is still correct (numeric results must still match).
    global gcount
    gcount = 0
    c = Counter()
    i = 0
    while i < n:
        c.bump()
        i = i + 1
    return gcount


def nested_while_global(n: int, m: int) -> int:
    # Nested while, inner loop reads/writes globals -> promotion/write-back order must be correct.
    global gcount
    gcount = 0
    i = 0
    while i < n:
        j = 0
        while j < m:
            gcount = gcount + 1
            j = j + 1
        i = i + 1
    return gcount


def read_only_global(n: int) -> int:
    # Global only read in the loop (not modified) -> can be cached in a slot.
    s = 0
    i = 0
    while i < n:
        s = s + gtouch
        i = i + 1
    return s


def index_loop(gl: list, n: int) -> int:
    # Non-entry function + checked subscript in the loop (may raise IndexError) -> no promotion.
    global gcount
    gcount = 0
    i = 0
    while i < n:
        gcount = gcount + gl[i]
        i = i + 1
    return gcount


gl = [1, 2, 3, 4]
gcount = 0
gi = 0
print("while_global0", loop_while_global(0), gcount)
print("while_global1", loop_while_global(1), gcount)
print("while_global3", loop_while_global(3), gcount)
print("with_call", loop_with_call(3), gcount)
print("with_vcall", loop_with_vcall(3), gcount)


def loop_with_rtcall(n: int) -> int:
    # Runtime call (str(), CallRt, not inlinable) -> has_call in loop -> no promotion.
    global gcount
    gcount = 0
    i = 0
    while i < n:
        s = str(i)
        if len(s) > 0:
            gcount = gcount + 1
        i = i + 1
    return gcount


print("with_rtcall", loop_with_rtcall(3), gcount)
print("nested", nested_while_global(2, 3), gcount)
print("read_only", read_only_global(4))
print("index_loop", index_loop(gl, 4))
# Module-level while (entry __pa_main): like sieve, a checked subscript in the loop body is allowed to promote,
# because an uncaught exception in the entry function terminates the process, so deferred write-back is unobservable.
top = 0
k = 0
while k < 4:
    top = top + gl[k]
    k = k + 1
print("top_level", top, k)

# --- expect ---
# while_global0 0 0
# while_global1 1 1
# while_global3 3 3
# with_call 30 30
# with_vcall 3 3
# with_rtcall 3 3
# nested 6 6
# read_only 12
# index_loop 10
# top_level 10 4
