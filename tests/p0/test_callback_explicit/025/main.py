
import redlib
import bluelib
from typing import Callable
def invoke(cb: Callable[[int], int]) -> int:
    return cb()
print(invoke(redlib.fetch), invoke(bluelib.fetch))

# --- expect ---
# 11 22
