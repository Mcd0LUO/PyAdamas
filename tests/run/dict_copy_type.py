# dict(other_dict) copy (P0 fix): element types must come from the argument.
# Inference used to degrade to dict[unknown, unknown] and print values as machine words.
d1 = {1: "a"}
x1 = dict(d1)
print(x1)
print(list(x1.items()))

d2 = {"a": 1}
x2 = dict(d2)
print(x2)
print(x2["a"])
print(len(x2))

# The copy is independent: changing the copy does not affect the original
x2["b"] = 2
print(d2)
print(x2)

# --- expect ---
# {1: 'a'}
# [(1, 'a')]
# {'a': 1}
# 1
# 1
# {'a': 1}
# {'a': 1, 'b': 2}
