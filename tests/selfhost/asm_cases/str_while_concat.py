s: str = ""
i: int = 0
while i < 3:
    s += "ab"
    i += 1
print(s, len(s))
for k in range(2):
    s += "z"
print(s, len(s))
