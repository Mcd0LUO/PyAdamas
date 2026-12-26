
from math import floor as rounder
def inside() -> int:
    from math import ceil as rounder
    return rounder(1.25)
print(rounder(1.25), inside(), rounder(1.25))

# --- expect ---
# 1 2 1
