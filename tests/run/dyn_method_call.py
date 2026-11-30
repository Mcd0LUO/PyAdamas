# 0.875（M3）：unknown/联合接收者的动态方法调用（运行期名字解析 + 单态 cache）。
class Box:
    v: int

    def __init__(self, v: int) -> None:
        self.v = v

    def get(self) -> int:
        return self.v


class DBox(Box):
    def twice(self) -> int:
        return self.v * 2


def call_get(x: Any) -> int:
    return x.get()


def call_twice(x: Any) -> int:
    return x.twice()


# 同调用点先 Box 后 DBox：缓存覆盖路径。
print(call_get(Box(5)))
print(call_get(DBox(7)))
print(call_twice(DBox(3)))

# 联合接收者：运行期按实际类型分派。
def call_union(x: Box | DBox) -> int:
    return x.get()


print(call_union(Box(11)))
print(call_union(DBox(13)))

# 非实例接收者 → TypeError。
try:
    call_get(3)
except TypeError:
    print("type-error")

# float 形参的方法暂时不允许动态调用（宁报错不静默错值）→ TypeError。
class Scaler:
    def scale(self, a: float) -> int:
        return 0


def call_scale(x: Any) -> int:
    return x.scale(2)


try:
    call_scale(Scaler())
except TypeError:
    print("float-type-error")

# --- expect ---
# 5
# 7
# 6
# 11
# 13
# type-error
# float-type-error
