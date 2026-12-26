# Descending order only flips key comparison direction; the key function is still called once per element in original order.
def key(v: int) -> int:
    print("key", v)
    return v % 2

xs = [2, 1, 4, 3]
print(sorted(xs, key=key, reverse=True))
print(xs)
xs.sort(key=lambda v: v % 2, reverse=True)
print(xs)
print(sorted(xs, key=lambda v: 0, reverse=True))
print(sorted(["ab", "bc", "ax", "ba"], key=lambda v: v[0], reverse=True))

# --- expect ---
# key 2
# key 1
# key 4
# key 3
# [1, 3, 2, 4]
# [2, 1, 4, 3]
# [1, 3, 2, 4]
# [1, 3, 2, 4]
# ['bc', 'ba', 'ab', 'ax']
