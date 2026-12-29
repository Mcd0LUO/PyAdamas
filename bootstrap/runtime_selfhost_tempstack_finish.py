def make(n: int) -> list[int]:
    out = []
    for i in range(n):
        out.append(i * i)
    return out


print(make(5))
a = [1, 2, 3]
b = [4, 5, 6]
c = a + b
print(c, len(c))
s = "a" + "b" + "c"
print(s, s.upper())
d = {"k": [1, 2], "m": (3, 4)}
print(d["k"][1], d["m"][0])
try:
    x = [1, 2, 3][5]
except IndexError:
    print("index")
finally:
    print("finally")
print([x * 2 for x in range(4)])
print(f"{1 + 2}-{'x' * 3}")
