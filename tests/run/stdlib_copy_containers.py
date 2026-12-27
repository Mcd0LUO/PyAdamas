# copy module (stdlib/copy.py): explicit entry per container type.
#
# Semantic boundary: PyAdamas is a statically typed compiler and isinstance cannot narrow an unknown parameter to
# a concrete container type, so 'one function for all containers' is impossible; explicit entries
# copy_list / copy_dict / deepcopy_list / deepcopy_dict are provided instead.
#
# Note: nested-container `==` compares element pointers in this project (known difference in docs/reference/compatibility.md),
# so deep copy is verified below with inner length + is identity, not ==.
import copy

xs: list = [1, 2, 3]
ys: list = copy.copy_list(xs)
ys.append(4)
print(len(xs))
print(len(ys))

d: dict = {"a": 1}
e: dict = copy.copy_dict(d)
e["b"] = 2
print(len(d))
print(len(e))

# Deep copy: inner containers are new objects (is False) with the same content length
nested: list = [[1, 2], [3]]
deep: list = copy.deepcopy_list(nested)
print(len(nested))
print(len(deep))
print(len(nested[0]))
print(len(deep[0]))
print(nested[0] is deep[0])

# Shallow copy: inner containers are shared (is True)
shallow: list = copy.copy_list(nested)
print(shallow[0] is nested[0])

# --- expect ---
# 3
# 4
# 1
# 2
# 2
# 2
# 2
# 2
# False
# True
