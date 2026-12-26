# set/frozenset literals and constructors (pa_dict_new + pa_dict_set;
# set(...) via seq_as_list + pa_set_from_list; empty set() via pa_dict_new).
s = {1, 2, 3}
t: set[int] = {4, 5}
u = set()
u.add(7)
v = set([8, 9])
w = set((10, 11))
x = set("ab")
y = frozenset({12, 13})
z = {"k", "m"}
print(len(s), len(t), len(u), len(v), len(w), len(x), len(y), len(z))
print(2 in s, 6 in s, 6 not in s)
s.add(6)
s.remove(2)
s.discard(99)
print(sorted(s), sorted(u))

# --- expect ---
# 3 2 1 2 2 2 2 2
# True False True
# [1, 3, 6] [7]
