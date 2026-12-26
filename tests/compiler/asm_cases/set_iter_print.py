# set iteration (pa_dict_key_at borrow + size-change check) and
# print(set) (empty set prints set(), known element domain loops keys).
s = {3, 1, 2}
total: int = 0
for x in s:
    total = total + x
print(total)
print(len(s))
print({1, 2, 3})
print(set())
print(sorted(frozenset({4, 5})))
print(sorted({"a", "b"}))

# --- expect ---
# 6
# 3
# {1, 2, 3}
# set()
# [4, 5]
# ['a', 'b']
