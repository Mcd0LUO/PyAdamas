# 容器参数入口守卫：静态 list[str]/list[list[str]] 里的永生字符串字面量
# 在关闭存活堆索引时也必须被识别为堆字符串；错配的动态列表仍在入口拒绝。
def f(xs: list[str]) -> int:
    return len(xs[0])


def h(xss: list[list[str]]) -> int:
    return len(xss[0][0]) + len(xss[1][0])


xs = ["alpha", "beta"]
print("flat", f(xs), f(["gamma"]))
xss = [["alpha"], ["beta"]]
print("nested", h(xss))
ys: list[object] = [123]
try:
    f(ys)
    print("bad unexpected")
except TypeError:
    print("bad blocked")

# --- expect ---
# flat 5 5
# nested 9
# bad blocked
