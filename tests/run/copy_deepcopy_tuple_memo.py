# copy.deepcopy memoizes rebuilt tuples so shared sub-tuples stay shared.
import copy

a = ([1],)
root = (a, a)
c = copy.deepcopy(root)
print("tuple_shared", c[0] is c[1], c[0][0] is a[0])
b = (1, 2)
print("unchanged", copy.deepcopy(b) is b)
t = ([1], 2)
ct = copy.deepcopy(t)
print("changed", ct is t, ct[0] is t[0], ct[0][0], ct[1])

# --- expect ---
# tuple_shared True False
# unchanged True
# changed False False 1 2
