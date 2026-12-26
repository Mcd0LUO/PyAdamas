# print-family barriers and borrow analysis (PYADAMAS_BORROW_OPT): semantics comparison
# pyadamas: borrow
#
# Background: print statement-level output lock (pa_print_lock/pa_print_unlock) and
# flush are sync entries without object args. They previously fell into classify_rt default
# -> Bad, so every function containing print was skipped by borrow analysis (__pa_main in obj_dispatch
# got zero benefit). This test pins: print borrows a value inside the borrow window,
# reusing the same borrowed value after print, printing the loop variable after the loop (borrowed value
# used across print), print(sep=/end=/flush=) PrintStr/PrintFlush paths,
# and adversarial shapes where a container is mutated in the loop and borrowing must be rejected.

class Shape:
    def __init__(self, w: int) -> None:
        self.w = w

    def area(self) -> int:
        return self.w


def print_each(xs: list[str]) -> int:
    """Borrow an element and print it directly (PrintStr pure write); lock/unlock each round."""
    total = 0
    for i in range(len(xs)):
        s = xs[i]
        total += len(s)
        print(s, end=";")
    print()
    return total


def print_then_use(xs: list[str]) -> int:
    """Print right after borrowing, then use it (print must not invalidate or take over the borrow)."""
    total = 0
    for s in xs:
        print(len(s), end=":")
        total += len(s)
    print()
    return total


def sum_then_print(xs: list[str]) -> int:
    """Print loop variable after the loop: the last borrowed element must remain valid."""
    total = 0
    for s in xs:
        total += len(s)
    print(s)
    return total


def debug_print(xs: list[int]) -> int:
    """print(sep=/end=/flush=): PrintStr/PrintFlush barrier paths without args."""
    total = 0
    for v in xs:
        total += v
        print(v, end=",", flush=True)
    print("|")
    return total


def pop_with_print(xs: list[str]) -> int:
    """Container mutated in the loop (pop) -> borrow must be rejected; output still matches CPython."""
    n = 0
    while xs:
        s = xs[-1]
        print(s, end=" ")
        xs.pop()
        n += 1
    print()
    return n


print(print_each(["a", "bb", "ccc"]))
print(print_then_use(["x", "yy", "zzz"]))
print(sum_then_print(["u", "vv"]))
print(debug_print([1, 2, 3]))
print(pop_with_print(["p", "q"]))

# Module top level (obj_dispatch shape): entry-private global container + global loop variable + print.
shapes = []
for i in range(5):
    shapes.append(Shape(i * 3))

total = 0
for r in range(2):
    for s in shapes:
        total += s.area()
        print(s.area(), end=" ")
print()
print(total)
print(s.area())

# --- expect ---
# a;bb;ccc;
# 6
# 1:2:3:
# 6
# vv
# 3
# 1,2,3,|
# 6
# q p 
# 2
# 0 3 6 9 12 0 3 6 9 12 
# 60
# 12
