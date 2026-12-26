# Three-module chain main -> mid -> defs, minimal shape from BUG_XMOD_METHOD.md.
from defs import Box
from mid import use

print(use(Box(42)))
print(use(7))

# --- expect ---
# 42
# 0
