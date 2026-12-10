def rep(n: int) -> str:
    out: str = ""
    i: int = 0
    while i < n:
        out += "ab"
        i += 1
    return out

print(rep(3))
print(len(rep(2)))
