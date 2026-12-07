# 容器相等：unknown 元素里的子容器按内容递归比较（0.951 补完，C2 边界审查）。
#
# 一边元素类型未知（list[unknown]）与已知 list[str] 比较时，降级层把两边都
# 降级成全 'x' 链；运行期 unknown_kind_value_eq 递归比较子容器。
# 基线 0.950 在 unknown 元素上按同一性比（False），本次修复后按内容比。
#
# 对拍：python3 tests/run/container_eq_nested_unknown.py 逐字节一致。


def nested_literal() -> None:
    inner: list = ['a']
    outer: list = [inner]
    print('nested-eq', outer == [['a']])
    print('nested-ne', outer == [['b']])


def nested_via_param(logs: list) -> None:
    logs.append(['a'])


def nested_param() -> None:
    x: list = []
    nested_via_param(x)
    print('param-eq', x == [['a']], x == [['b']])


nested_literal()
nested_param()

# --- expect ---
# nested-eq True
# nested-ne False
# param-eq True False
