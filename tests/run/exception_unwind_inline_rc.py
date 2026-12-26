# Exception unwind + inlining: heap slot refs in skipped frames must be released, slots cleared after normal return,
# otherwise reusing the slot in a loop leaks refs or double-frees. Output must match CPython.
def repeat(unit: str, n: int) -> str:
    out: str = ""
    i: int = 0
    while i < n:
        out = out + unit
        i += 1
    return out


def raise_on_even(n: int) -> int:
    text: str = repeat("ab", 3)
    nums: list[int] = list(range(n % 3 + 2))
    if n % 2 == 0:
        raise ValueError(text)
    return len(text) + len(nums)


def wrapper(n: int) -> int:
    return raise_on_even(n)


i: int = 0
raised: int = 0
returned: int = 0
checksum: int = 0
while i < 2000:
    try:
        checksum += wrapper(i)
        returned += 1
    except ValueError as e:
        raised += 1
        checksum += len(repeat("z", 3))
    i += 1

print(raised, returned, checksum)


def checked(n: int) -> int:
    words: list[str] = ["a", "b", "c"]
    text: str = repeat("q", 2)
    return len(text) + len(words) + n


total: int = 0
j: int = 0
while j < 1000:
    total += checked(j)
    j += 1
print(total)


# Recursive functions are not inlined: exception skips a real call frame. Local heap values must be
# released via frame record; read-only param tag is borrowed and must not be released.
def frame_leak(n: int, tag: str) -> int:
    payload: list[int] = list(range(n % 3 + 2))
    text: str = tag + "!"
    if n % 2 == 0:
        raise ValueError(text)
    if n > 1:
        return frame_leak(n - 1, tag)
    return len(text) + len(payload)


caught: int = 0
returns: int = 0
seq: int = 0
k: int = 0
while k < 500:
    try:
        seq += frame_leak(k % 6, "n" + str(k % 4 + 1))
        returns += 1
    except ValueError:
        caught += 1
    k += 1
print(caught, returns, seq)


# Overwritten param slot: inlined body caught in same function's handler, next round the old ref
# in the param slot must be released before being overwritten by the arg (no frame unwind).
def overwritten(s: list[int], n: int) -> int:
    if n < 0:
        s = []
    if n % 2 == 0:
        raise ValueError("b")
    return len(s)


ok: int = 0
m: int = 0
while m < 500:
    try:
        ok += overwritten([1, 2, 3], m)
    except ValueError:
        pass
    m += 1
print(ok)

# --- expect ---
# 1000 1000 12000
# 504500
# 416 84 504
# 750
