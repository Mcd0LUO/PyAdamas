# P5 收尾（dynattr）：内建 getattr()/hasattr() 在属性名是**运行期值**时的完整解析。
#
# 旧实现：非字面量名直接落 pa_attr_get/pa_attr_has —— 只看实例的动态 dict。
# 于是静态字段返回缺省值 / False、__getattr__ 完全不参与、方法名的 hasattr
# 也是 False（全是静默错值）。现在与属性读同一条链：
#   __getattribute__ → 实例 dict → MRO 字段表 → __getattr__
# getattr 无缺省时缺属性抛 AttributeError；有缺省时返回缺省；hasattr 认
# 「方法名」和「类声明了钩子」两种情况。


class Plain:
    def __init__(self) -> None:
        self.num: int = 7
        self.text: str = "hi"


p = Plain()
k_num = "num"
k_text = "text"
k_missing = "missing"
# 静态字段：旧实现返回 0 / False（静默错值）
print(getattr(p, k_num))
print(getattr(p, k_text))
print(hasattr(p, k_num), hasattr(p, k_text), hasattr(p, k_missing))
print(getattr(p, k_num) + 1)
# 没给缺省 + 缺属性 → AttributeError（CPython 同）
try:
    print(getattr(p, k_missing))
except AttributeError:
    print("attr-error")
# 给缺省 → 返回缺省（int / str 两种堆性）
print(getattr(p, k_missing, -1))
print(getattr(p, k_missing, "fallback"))


class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def size(self) -> int:
        return self.base * 2

    def __getattr__(self, name: str) -> int:
        return 42


b = Proxy(5)
k_base = "base"
k_nope = "nope"
k_size = "size"
# 静态字段 / __getattr__ / 方法名的 hasattr
print(getattr(b, k_base))
print(getattr(b, k_nope))
print(hasattr(b, k_base), hasattr(b, k_nope), hasattr(b, k_size))
print(getattr(b, k_nope, -1))
print(getattr(b, k_base, -1))
# dict 优先：setattr 挂上的名字命中 dict，不落 __getattr__
setattr(b, "extra", 99)
k_extra = "extra"
print(getattr(b, k_extra), hasattr(b, k_extra))
setattr(b, "extra", 100)
print(getattr(b, k_extra, 0))


class All:
    def __getattribute__(self, name: str) -> int:
        return 9

    def __getattr__(self, name: str) -> int:
        return 42


a = All()
k_any = "anything"
# __getattribute__ 覆盖所有读（含 hasattr：CPython 会拿到 9，不抛 → True）
print(getattr(a, k_any))
print(hasattr(a, k_any))
# --- expect ---
# 7
# hi
# True True False
# 8
# attr-error
# -1
# fallback
# 5
# 42
# True True True
# 42
# 5
# 99 True
# 100
# 9
# True
