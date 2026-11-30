# Callable[[T], R] 注解：函数值跨模块/跨变量传递后按静态签名间接调用（M4 基础）。
def apply(f: Callable[[int], int], n: int) -> int:
    acc = 0
    for i in range(n):
        acc += f(i)
    return acc

def cb(x: int) -> int:
    return x + 1

g: Callable[[int], int] = cb
print(apply(cb, 5))
print(g(3))

# --- expect ---
# 15
# 4
