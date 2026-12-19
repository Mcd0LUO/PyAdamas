# `zip(..., strict=False)`（0.952）。
#
# 现代 Python 代码里常见显式 `strict=False`，原来报
# `zip() does not take keyword arguments here`。
#
# `strict=False` 就是默认行为（补一次求值即可）；`strict=True` 需要长度一致性
# 检查，目前明确报不支持（不静默）。
print(list(zip([1, 2], 'ab', strict=False)))
print(list(zip([1, 2, 3], 'ab', strict=False)))
print(list(zip([], [], strict=False)))

# --- expect ---
# [(1, 'a'), (2, 'b')]
# [(1, 'a'), (2, 'b')]
# []
