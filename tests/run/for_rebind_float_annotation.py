# 显式标注的 for 目标在重绑定时必须保留标注类型（P0-1，historical design notes §4.1）。
#
# 历史形态：`x: float = 0.0; for x in [1, 2]: print(x)` 在自举前端里标注被
# for 目标的 int 绑定覆盖，x 退化成 int，打印 1/2 而非 1.0/2.0（静默错值）。
#
# 对拍口径：pyadamas 文档化语义（562_for_rebind_types.py）——**显式标注**的
# for 目标按元素类型转换（int 元素写进 float 槽 → 1.0/2.0）。CPython 不做这种
# 转换（打印 1/2），这里钉的是 pyadamas/C++ 口径而不是 CPython 口径。
# 未标注目标保持元素类型且不允许 int↔float 换表示（u 只为 int）。
# 输出为纯整数/浮点文本，无墙钟、无指针，可逐字节比较。

x: float = 0.0
for x in [1, 2]:
    print(x)

v: float = 0.0
for v in [1, 2, 1.5]:
    print(v)

for u in [1, 2]:
    pass
print(u)

# --- expect ---
# 1.0
# 2.0
# 1.0
# 2.0
# 1.5
# 2
