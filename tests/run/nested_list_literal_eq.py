# 函数内嵌套 list 字面量判等必须按内容递归比较（P0-2，historical design notes §4.2）。
#
# 历史形态：函数内 `outer: list = [inner]` 与 `[['a']]` 比较时，自举前端把
# 元素类型推得过细（list[list[unknown]] vs list[str]），判等退化成浅比较 /
# 指针比较 → False（CPython True）。顶层版本不复现，必须在函数里。
#
# 覆盖：嵌套字面量判等、更深一层、混合元素嵌套、经函数参数 append 的嵌套
# 列表、dict 值里的嵌套列表。输出为纯文本，与 CPython 3.14 逐字节一致。

def nested_literal() -> None:
    inner: list = ['a']
    outer: list = [inner]
    print('nested-eq', outer == [['a']])
    print('nested-ne', outer == [['b']])
    print('nested-len', len(outer), len(outer[0]))
    deep: list = [[['x']]]
    print('deep-eq', deep == [[['x']]], deep == [[['y']]])
    mixed: list = [[1, 2], ['a']]
    print('mixed-eq', mixed == [[1, 2], ['a']], mixed == [[1, 3], ['a']])


def nested_via_param(logs: list) -> None:
    logs.append(['a'])


def nested_param() -> None:
    x: list = []
    nested_via_param(x)
    print('param-eq', x == [['a']], x == [['b']])


def nested_in_dict() -> None:
    d: dict = {}
    d['k'] = [['z']]
    print('dict-eq', d == {'k': [['z']]}, d['k'] == [['z']])


nested_literal()
nested_param()
nested_in_dict()

# --- expect ---
# nested-eq True
# nested-ne False
# nested-len 1 1
# deep-eq True False
# mixed-eq True False
# param-eq True False
# dict-eq True True
