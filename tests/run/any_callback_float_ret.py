# C1 回归：unknown 被调者返回 float / int 时，赋给 float 目标（列表元素 / 名字槽）
# 走「直接 double 位模式返回」快路径，int 返回值要按 coerce 语义转成 float。
def apply_list(f: Any, xs: list[float]) -> None:
    for i in range(len(xs)):
        xs[i] = f(i)

def cbf(n: int) -> float:
    return float(n) * 1.5

def cbi(n: int) -> int:
    return n + 1

def to_name(f: Any) -> float:
    z: float = 0.0
    z = f(3)
    return z

xs: list[float] = [0.0] * 3
apply_list(cbf, xs)
print(xs[0], xs[1], xs[2])
apply_list(cbi, xs)
print(xs[0], xs[1], xs[2])
print(to_name(cbi))

# --- expect ---
# 0.0 1.5 3.0
# 1.0 2.0 3.0
# 4.0
