# R48 P0：多行表达式的行号元数据（stage0 每个元素按自己 token 所在行标注）。
# 跨行 list/tuple 字面量的 const/一元/list.new 行号必须逐字节一致。
vals = [0, 1, -1, 7,
        -7, 10, -10, 12345]
s = 0
for v in vals:
    s = s + v
print(s)


def diag() -> list[float]:
    ident: list[float] = [1.0, 0.0,
                          0.0, 1.0]
    return ident


print(diag())
