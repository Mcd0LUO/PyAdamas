s: str = "x"
l: list[int] = [1, 2]
l.append(len(s))
print(s, l[0], l[len(l) - 1], len(l))
s += "y"
l[0] = len(s)
print(s, l[0])
