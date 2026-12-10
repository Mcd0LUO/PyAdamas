# list[int] 字面量 / 下标读 / 下标写 / len / 负下标
xs: list[int] = [5, 6, 7, 8]
print(len(xs))
print(xs[0])
print(xs[3])
print(xs[-1])
print(xs[-2])
xs[0] = 50
xs[-1] = 80
print(xs[0])
print(xs[3])
empty: list[int] = []
print(len(empty))
empty.append(1)
empty.append(2)
print(len(empty))
print(empty[0] + empty[1])
nested: list[int] = [1, 2]
nested.append(len(nested))
print(len(nested))
print(nested[2])
