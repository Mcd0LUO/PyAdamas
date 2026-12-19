# 0.877（M3）：unknown/联合接收者的动态属性读（字段，沿 MRO 链）。
class P:
    x: int

    def __init__(self, x: int) -> None:
        self.x = x


class Sub(P):
    y: int

    def __init__(self, x: int, y: int) -> None:
        P.__init__(self, x)
        self.y = y


def getx(p: Any) -> int:
    return p.x


print(getx(P(5)))
print(getx(Sub(9, 1)))  # 继承字段：走 MRO 链上父类的字段表

# 联合接收者：按实际类型查字段；缺字段 → AttributeError。
class Q:
    y: int

    def __init__(self, y: int) -> None:
        self.y = y


def getx2(p: P | Q) -> int:
    return p.x


print(getx2(P(7)))
try:
    getx2(Q(1))
except AttributeError:
    print("attr-error")

# 非实例接收者 → TypeError。
try:
    getx(3)
except TypeError:
    print("type-error")

# 堆字段读 + 反复读：RC 不泄漏/不崩溃（值按 unknown 域保守 retain）。
class S:
    name: str

    def __init__(self, n: str) -> None:
        self.name = n


def show(s: Any) -> None:
    print(s.name)


for i in range(500):
    if i == 0:
        show(S("hello"))
# 0.879：动态属性写（普通字段）。
def setx(p: Any, v: int) -> None:
    p.x = v


o = P(1)
setx(o, 42)
print(o.x)


def setx2(p: P | Q, v: int) -> None:
    p.x = v


try:
    setx2(Q(1), 5)
except AttributeError:
    print("write-attr-error")

try:
    setx(3, 5)
except TypeError:
    print("write-type-error")

# 堆字段反复写：旧值 dec / 新值 inc / 写屏障。
def setname(s: Any, n: str) -> None:
    s.name = n


s = S("a")
for i in range(500):
    setname(s, str(i))
print(s.name)

# --- expect ---
# 5
# 9
# 7
# attr-error
# type-error
# hello
# 42
# write-attr-error
# write-type-error
# 499
