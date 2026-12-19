# dict.fromkeys(iterable[, value])（0.952）：用可迭代的元素当键建字典。
print(dict.fromkeys(["a", "b"], 0))
print(dict.fromkeys(range(3)))
print(dict.fromkeys("xy", 7))
print(dict.fromkeys((1, 2), "v"))
print(len(dict.fromkeys([])))
print(dict.fromkeys(["k"], [1])["k"])

# --- expect ---
# {'a': 0, 'b': 0}
# {0: None, 1: None, 2: None}
# {'x': 7, 'y': 7}
# {1: 'v', 2: 'v'}
# 0
# [1]
