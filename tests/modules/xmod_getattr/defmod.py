# P2-C2：跨模块 __getattr__（S0 审计「lower 写且无前置 front 写」的覆盖缺口）。
#
# 现状（0.952）：typecheck 对定义了 __getattr__ / __getattribute__ 的类放行
# 缺失属性读（typecheck/expr_attr.cpp:378，front **不**置 needs_dict）；到 lower
# 才在 expr_assign.cpp:640 补写 needs_dict=true 并降级成 pa_attr_get（动态 dict 读）。
# 运行期目前没有 __getattr__ 派发：pa_attr_get 查不到就返回缺省值 0。
# => 本用例把 __getattr__ 写成返回 0，CPython 期望恰好等于 pya 动态路径的缺省值，
#    因此能进默认套件、同时触发审计关心的「lower 写无 front 写」路径。
#    __getattr__ 返回非 0 时当前编译器会静默错值 0（已实测，不写成断言）。
class Proxy:
    def __init__(self, base: int) -> None:
        self.base: int = base

    def __getattr__(self, name: str) -> int:
        return 0


def make(v: int) -> Proxy:
    return Proxy(v)
