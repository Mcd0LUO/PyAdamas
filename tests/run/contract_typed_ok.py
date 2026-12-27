# pyadamas: strict-contract
# 0.868: a fully annotated export surface also passes in contract mode.
def add(a: int, b: int) -> int:
    return a + b

print(add(2, 3))

# --- expect ---
# 5
