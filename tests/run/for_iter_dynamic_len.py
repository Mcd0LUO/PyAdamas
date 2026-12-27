# for iteration semantics: the iterator binds to the entry object and checks the current length each round (CPython contract)
# Pins 95ad9f5 (loop body may change length -> re-read len each round):
#   * snapshot iteration (xs[:]) does not see appended elements;
#   * direct iteration sees appended elements (bounded form to avoid endless growth);
#   * rebinding the iteration name in the loop body changes only the local name, not the list being iterated.

# 1) Snapshot semantics: append does not enter this round's iteration
xs = [1, 2, 3]
seen: list[int] = []
for x in xs[:]:
    seen.append(x)
    xs.append(x * 10)
print(seen, xs)

# 2) Direct iteration: appended elements are iterated too (append only twice to stay bounded)
b = [1, 2, 3]
n = 0
total = 0
for x in b:
    if n < 2:
        b.append(x + 10)
    n += 1
    total += x
print(total, b)

# 3) Rebind the iteration name: the iterator still binds to the entry object
def rebind(xs: list[int]) -> int:
    s = 0
    for x in xs:
        xs = [1]
        s += x
    return s
print(rebind([1, 2, 3]))

# 4) Rebind to a slice
def rebind_slice(xs: list[int]) -> int:
    s = 0
    for x in xs:
        xs = xs[1:]
        s += x
    return s
print(rebind_slice([1, 2, 3]))

# 5) Rebind to an empty list
def rebind_empty(xs: list[int]) -> int:
    s = 0
    for x in xs:
        xs = []
        s += x
    return s
print(rebind_empty([4, 5]))

# 6) A function call in the body appends (to the list being iterated), bounded
def add(x: int, ys: list[int]) -> int:
    if len(ys) < 6:
        ys.append(x * 2)
    return x

def call_mutate(zs: list[int]) -> int:
    t = 0
    for x in zs:
        t += add(x, zs)
    return t
print(call_mutate([1, 2, 3]))

# 7) pop in the body: the iterator ends early without going out of bounds
p = [1, 2, 3, 4]
cnt = 0
for x in p:
    p.pop()
    cnt += 1
print(cnt, p)

# 8) Iterating an empty list: elements appended in the body are not seen (the iterator ends immediately)
def grow_from_empty(es: list[int]) -> int:
    k = 0
    for x in es:
        es.append(1)
        k += 1
    return k
print(grow_from_empty([]))

# --- expect ---
# [1, 2, 3] [1, 2, 3, 10, 20, 30]
# 29 [1, 2, 3, 11, 12]
# 6
# 6
# 9
# 18
# 2 [1, 2]
# 0
