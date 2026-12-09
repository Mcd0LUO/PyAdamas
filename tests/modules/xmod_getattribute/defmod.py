# P2-C2：跨模块 __getattribute__（与 __getattr__ 同一条 lower-only needs_dict 缺口）。
#
# 现状：typecheck 同样因 __getattribute__ 放行缺失属性读、front 不置 needs_dict；
# lower 的 attr-read-fallback 才写 needs_dict 并降级成 pa_attr_get。运行期没有
# __getattribute__ 派发，缺省读返回 0；本用例返回 0 使 CPython 期望与之相同。
#
# 注意：CPython 里 __getattribute__ 会拦截**所有**读（含已有字段），所以本用例
# 只读缺失属性，不读 self.base（pya 对静态字段仍走直接偏移，两者会不同）。
class Proxy2:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattribute__(self, name: str) -> int:
        return 0


def make(v: int) -> Proxy2:
    return Proxy2(v)
