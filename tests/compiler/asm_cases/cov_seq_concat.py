# R56 covmod canonical：list / tuple 拼接（ListCopy + ListExtend）。
a: list[int] = [1, 2]
b: list[int] = [3]
c: list[int] = a + b
print(c, a, b)
print((a + b) + [4])
xs: list[str] = ["p"]
print(xs + ["q", "r"])


def cat(t: tuple[int, int], u: tuple[int, int]) -> None:
    print(t + u)


cat((1, 2), (3, 4))

# --- expect ---
# [1, 2, 3] [1, 2] [3]
# [1, 2, 3, 4]
# ['p', 'q', 'r']
# (1, 2, 3, 4)
