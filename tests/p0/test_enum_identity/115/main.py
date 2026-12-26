
from enum import Enum
import colors
class Color(Enum):
    ONE = 1
print(len(Color), len(colors.Color))

# --- expect ---
# 1 2
