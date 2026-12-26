# `zip(..., strict=False)`.
#
# Modern Python code often writes explicit `strict=False`, previously reported
# `zip() does not take keyword arguments here`.
#
# `strict=False` is just default behavior (one evaluation); `strict=True` requires length consistency
# check and is explicitly unsupported (not silent).
print(list(zip([1, 2], 'ab', strict=False)))
print(list(zip([1, 2, 3], 'ab', strict=False)))
print(list(zip([], [], strict=False)))

# --- expect ---
# [(1, 'a'), (2, 'b')]
# [(1, 'a'), (2, 'b')]
# []
