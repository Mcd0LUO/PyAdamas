# list[unknown] iteration (empty-list hole with no evidence -> stage0 loop var unknown).
a: list = []
print(len(a))
s: int = 0
for v in a:
    s += 1
    print(v)
print(s)
