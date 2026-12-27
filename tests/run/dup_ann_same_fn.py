# B2 regression: after declaring a same-name variable twice in one function (same type), method calls still use the static lane.
class N:
    v: int
    def __init__(self, v: int) -> None:
        self.v = v

def f(flag: bool, first: N) -> list[N]:
    if flag:
        elts: list[N] = [first]
        elts.append(N(2))
        return elts
    elts: list[N] = [first]
    elts.append(N(3))
    return elts

print(f(True, N(1))[1].v)
print(f(False, N(1))[1].v)

# --- expect ---
# 2
# 3
