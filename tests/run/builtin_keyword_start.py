print(list(enumerate(["a", "b"], start=10)))
print(list(enumerate([], start=5)))
print(list(enumerate("xy", start=2)))
for i, v in enumerate(["p", "q"], start=7):
    print(i, v)
print(sum([1, 2, 3], start=100))
print(sum([], start=5))
print(sum((x * 2 for x in [1, 2, 3]), start=10))
print(sum([1, 2], 3))
print(sum(range(4), start=10))

# --- expect ---
# [(10, 'a'), (11, 'b')]
# []
# [(2, 'x'), (3, 'y')]
# 7 p
# 8 q
# 106
# 5
# 22
# 6
# 16
