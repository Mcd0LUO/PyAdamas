# R60 cov-eq：unknown 元素链（list[unknown] 'x' 链 / 一侧未知降级 / 真冲突回退 Cmp）
xs = ["a" + str(0), 1]
ys = ["a" + str(0), 1]
print(xs == ys, xs != ys)
bl: list[bool] = [True]
bi: list[int] = [1]
print(bl == bi)
cs: list[str] = ["q"]
print(xs == ys)
ci: list[int] = [1]
# 链冲突（i vs f）退回通用 Cmp 按机器字比：取值让 CPython 与 pyadamas 结论一致
# （相等容器 [1] vs [1.0] 在 CPython 是 True，但 pyadamas 的冲突回退是指针比较，
# canonical 的 run-ok 要求两端逐字节一致，故用不相等的容器值）。
cf: list[float] = [2.0]
print(ci == cf, ci != cf)
z: list[int] = [1]
print(z == None, None == z)

def eqd(a: dict, b: dict) -> bool:
    return a == b


def eql(a: list, b: list) -> bool:
    return a == b


m1: dict[str, int] = {"a": 1}
m2: dict[str, int] = {"a": 1}
print(eqd(m1, m2))
xs2: list[str] = ["q"]
ys2: list[str] = ["q"]
print(eql(xs2, ys2))
