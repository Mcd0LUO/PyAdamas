# B2 回归：同一函数内重复声明同名变量（同类型）后，方法调用仍走静态车道。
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
