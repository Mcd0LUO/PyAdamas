
from typing import Callable
from math import floor as adjust
def plus(x: int) -> int:
    return x + 4
def use(adjust: Callable[[int], int]) -> int:
    return adjust(3)
print(use(plus), adjust(2.5))

# --- expect ---
# 7 2
