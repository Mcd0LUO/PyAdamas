t = (1, 2.5, False, "ok")
it = iter(t)
print(next(it), next(it), next(it), next(it), next(it, 9))
for i, x in enumerate(t):
    print(i, x)
for a, b in zip(t, [1, 2, 3, 4]):
    print(a, b)
print(list(t))
print(list(enumerate(t)))
print(list(zip([1, 2, 3, 4], t)))

def consume(seq: object) -> None:
    it = iter(seq)
    print(next(it, "empty"), next(it, "empty"), next(it, "empty"))
consume([1.5, 2.25])
consume([1, 2])
consume("ab")

# --- expect ---
# 1 2.5 False ok 9
# 0 1
# 1 2.5
# 2 False
# 3 ok
# 1 1
# 2.5 2
# False 3
# ok 4
# [1, 2.5, False, 'ok']
# [(0, 1), (1, 2.5), (2, False), (3, 'ok')]
# [(1, 1), (2, 2.5), (3, False), (4, 'ok')]
# 1.5 2.25 empty
# 1 2 empty
# a b empty
