# Overwriting a global heap object: retain the new value, write the global, then release the old value.
def tracked(n: int):
    try:
        yield n
        yield n * 10
        yield n * 100
        yield n * 1000
    finally:
        if n == 1:
            observe_release()
        elif n == 3:
            print("release", n)


# On first write, the native global slot's old value is a null pointer.
current = tracked(1)
saved = tracked(0)


def replace_current(n: int) -> None:
    global current
    current = tracked(n)


def observe_release() -> None:
    # The old value's destructor must see the new value; reentrant writes must not be overwritten by the outer one.
    print("published", next(current))
    replace_current(3)
    print("reentered", next(current))


print("start", next(current))
replace_current(2)
print("after", next(current))

# Self-assignment when no other holder; then let two globals share the same generator.
current = current
saved = current
replace_current(4)
print("alias", next(saved))
current = saved
saved = tracked(0)
print("retained", next(current))
replace_current(0)
print("done")

# --- expect ---
# start 1
# published 2
# reentered 3
# after 30
# alias 300
# retained 3000
# release 3
# done
