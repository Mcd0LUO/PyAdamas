# llabs takes and returns 64-bit values on both LP64 and LLP64.
# Direct call without declarations: `from c import` binds default-library symbols via dlsym RTLD_DEFAULT,
# with no cdecl/.cpya declarations. Contract (ctypes-style, caller owns ABI):
#   float arg -> C double; int/bool -> i64; str -> char*;
#   return is double if any float arg, else int; scalar annotations can override the return ABI.
from c import sqrt, strlen, llabs
from c import pow as cpow
from c import getpid

print(sqrt(2.0))
print(sqrt(9.0))
print(cpow(2.0, 10.0))
print(strlen("hello"))
print(llabs(-1234567890123))

# Annotation sets the return ABI
r: float = sqrt(2.0)
print(r)

# Function return annotations work the same way
def half(x: float) -> float:
    return sqrt(x)
print(half(9.0))

# No-arg int return
print(getpid() > 0)

# Aliased import: the symbol name is still the C-side pow
print(cpow(3.0, 4.0))
# --- expect ---
# 1.4142135623730951
# 3.0
# 1024.0
# 5
# 1234567890123
# 1.4142135623730951
# 3.0
# True
# 81.0
