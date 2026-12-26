# isinstance 对 object/unknown 值必须查运行期类型标签（P0-4，historical design notes §4.4）。
#
# 历史形态：`o: object = 1; print(isinstance(o, int))` 在自举前端恒 False
# （契约口径把类型标签关掉，生产默认按源码出现 isinstance 按需开）。
# 覆盖：object 变量、形参动态值、float/list/bool 静态已知、否定分支。
# 输出与 CPython 3.14 逐字节一致（bool 是 int 子类口径同 CPython）。

def h(o: object) -> int:
    return 1 if isinstance(o, int) else 0


o: object = 1
print(isinstance(o, int))
print(h(1), h("x"), h(None), h(0))
print(isinstance(1.5, float), isinstance([1], list), isinstance(True, int))
print(isinstance(o, str), isinstance(o, object), isinstance(o, bool))

# --- expect ---
# True
# 1 0 0 1
# True True True
# False True False
