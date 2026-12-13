# pyadamas: type-tags
# unknown/object 值的 repr 按运行期类型码分派（R72 P0 清单 #6，329 同族）。
#
# 历史形态：契约口径（TYPE_TAGS=0）下 repr(unknown) 只能靠堆探针：None/bool
# 打成 0/1、tuple 打成 list、set 打成内部 dict、bytes 打成 'xy'。生产默认
# 按需开标签；本用例显式声明 type-tags 钉住标签口径。输出与 CPython 3.14
# 逐字节一致。

def show(x: object) -> None:
    print(repr(x))


show(None)
show(True)
show(False)
show(0)
show(2.5)
show((1, 2))
show(())
show({1, 2})
show(b"xy")
show([1, "a", 2.5])
show({"k": [1, 2]})

# --- expect ---
# None
# True
# False
# 0
# 2.5
# (1, 2)
# ()
# {1, 2}
# b'xy'
# [1, 'a', 2.5]
# {'k': [1, 2]}
