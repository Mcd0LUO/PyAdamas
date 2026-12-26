# list += literal / variable / self-concatenation
a: list[int] = [1, 2]
a += [3, 4]
print(len(a))
print(a[0], a[1], a[2], a[3])
b: list[int] = [9, 10]
a += b
print(len(a))
print(a[4], a[5])
c: list[int] = [1]
c += c
print(len(c))
print(c[0], c[1])

def grow(xs: list[int], extra: list[int]) -> int:
    xs += extra
    return len(xs)

d: list[int] = [1]
print(grow(d, [2, 3, 4]))
print(d[3])
