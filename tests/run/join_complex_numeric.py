# join(int/float, complex) should be complex (CPython numeric tower).
# It used to fall to t_unknown(): the ternary stuffed a complex into an 8-byte unknown slot, printing
# read the complex's heap pointer as an integer (printing a 9xxxxx address); the else branch int/float was not converted
# to complex, so taking the int side dereferenced 1 as a complex pointer and segfaulted.

def pick(c: bool) -> None:
    x = 1 if c else 1j
    print(x)

def pick2(c: bool) -> None:
    y = 2.5 if c else 3j
    print(y)

def via_if(c: bool) -> None:
    v = 1
    if c:
        v = 1j
    print(v)

pick(True)
pick(False)
pick2(True)
pick2(False)
via_if(True)
print(1 + 1j)
# --- expect ---
# (1+0j)
# 1j
# (2.5+0j)
# 3j
# 1j
# (1+1j)
