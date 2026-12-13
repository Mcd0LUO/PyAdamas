# pyadamas: type-tags
# unknown 槽/容器元素在类型标签口径下的 RC 与 repr（R72 P0 清单 #7，331 同族）。
#
# 历史形态：take((7, 8)) 经 object 返回后标签丢失（tuple 打成 list、set 打成
# 内部 dict、bytes 打成 str）。本用例钉标签口径下 unknown 形参/返回值的
# 容器类型保持。输出与 CPython 3.14 逐字节一致。

def take(x: object) -> object:
    return x


t: object = take((7, 8))
print(repr(t))
u: object = take({9})
print(repr(u))
w: object = take(b"q")
print(repr(w))

# --- expect ---
# (7, 8)
# {9}
# b'q'
