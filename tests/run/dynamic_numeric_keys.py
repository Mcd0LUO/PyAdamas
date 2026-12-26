# Dynamic numeric keys: equality and hash agree; None vs 0 identity is separated by canonical singleton boxes.

def equal_hash(x: object) -> bool:
    return hash(x) == hash(0)

print(hash(0.0) == hash(0), hash(-0.0) == hash(0))
print(hash(False) == hash(0), hash(1.0) == hash(1))
print(equal_hash(0.0), equal_hash(False))

d: dict[object, str] = {}
d[0] = "zero"
d[False] = "false"
d[0.0] = "float"
d[-0.0] = "negzero"
print(len(d), d[0], d[0.0], d[False], d[-0.0])

d2: dict[object, str] = {}
d2[1.0] = "float"
d2[1] = "int"
print(len(d2), d2, d2[1], d2[1.0])

s: set[object] = {0, False, 0.0, -0.0}
print(len(s), 0 in s, 0.0 in s, 1.0 in s)

z = next(iter([0.0]), None)
print(z is None, isinstance(z, float), z == 0, hash(z) == hash(0))
e: dict[object, str] = {}
e[z] = "boxed"
e[0] = "plain"
print(len(e), e[z], e[0])

# --- expect ---
# True True
# True True
# True True
# 1 negzero negzero negzero negzero
# 1 {1.0: 'int'} int int
# 1 True True False
# False True True True
# 1 plain plain
