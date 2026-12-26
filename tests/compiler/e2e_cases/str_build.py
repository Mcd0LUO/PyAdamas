# build a string with str(int) in a loop
s: str = ""
i: int = 0
while i < 5:
    s += str(i)
    i += 1
print(s)
print(len(s))

parts: str = ""
for i in range(1, 6):
    parts += str(i * i)
    parts += ","
print(parts)
print(len(parts))

def rep(n: int) -> str:
    out: str = ""
    for i in range(n):
        out += "ab"
    return out

r: str = rep(3)
print(r)
print(len(r))
