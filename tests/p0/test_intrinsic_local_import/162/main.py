
from itertools import combinations as pick
def local() -> int:
    from itertools import permutations as pick
    return len(list(pick([1, 2, 3], 2)))
def outer() -> int:
    return len(list(pick([1, 2, 3], 2)))
print(outer(), local(), outer())

# --- expect ---
# 3 6 3
