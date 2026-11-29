# 三层链：main -> mid -> defs，复现 BUG_XMOD_METHOD.md 的最小形状。
from defs import Box
from mid import use

print(use(Box(42)))
print(use(7))

# --- expect ---
# 42
# 0
