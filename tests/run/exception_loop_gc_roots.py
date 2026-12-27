# One hundred thousand exception loops: exception values constructed by raise and except-as-e bindings undergo major GC
# during later allocations. The GC root set only recognizes the global root table / temp value stack / frame records / registers,
# so this pins two past use-after-free bugs:
#   1) the multi-arg args table held on runtime globals between raise and accept was not registered as a root and was swept
#      as garbage; accept then rc_inc'd reused memory (SIGSEGV, rc=139);
#   2) exception construction allocates further (args list, message string, cause recursion), and the half-built value not yet
#      handed to the caller was on no root, swept into dangling pointers.
# Both only appear at large scale with major GC; under 20k iterations nothing shows.
def make(i: int) -> int:
    text: str = "ababab"
    if i % 2 == 0:
        raise ValueError(text)
    return len(text)


def deep(i: int) -> int:
    payload: list[int] = list(range(i % 3 + 2))
    text: str = "ab" * (i % 4 + 1)
    if i % 5 == 0:
        raise ValueError(text)
    return len(payload) + len(text)


i: int = 0
raised: int = 0
returned: int = 0
checksum: int = 0
while i < 100000:
    try:
        checksum += make(i)
        returned += 1
    except ValueError as e:
        raised += 1
        checksum += len(e.args)
    i += 1
print(raised, returned, checksum)

j: int = 0
caught: int = 0
total: int = 0
while j < 1000:
    try:
        total += deep(j)
    except ValueError:
        caught += 1
    j += 1
print(caught, total)

# --- expect ---
# 50000 50000 350000
# 200 6399
