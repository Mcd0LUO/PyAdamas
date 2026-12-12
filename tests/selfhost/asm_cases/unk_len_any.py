# R59 T-COV cov-unk：unknown 值域的 len()（stage0 builtin AnyLen 分支）。
# 多态调用点让形参退化成 unknown；len 必须走运行期探针 pa_any_len，
# 不能按 list 布局硬解引用（int/None 抛 TypeError）。


def sizeof(x) -> int:
    return len(x)


print('list', sizeof([1, 2, 3]))
print('dict', sizeof({'a': 1}))
print('str', sizeof('hello'))

try:
    n = sizeof(7)
    print('int', n)
except TypeError as e:
    print('int-raises', 'has no len()' in str(e))

try:
    n = sizeof(None)
    print('none', n)
except TypeError as e:
    print('none-raises', 'has no len()' in str(e))