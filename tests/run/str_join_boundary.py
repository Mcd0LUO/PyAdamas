# str.join 边界与形态：空表 / 单元素 / 多字符元素 / 非空分隔符 / 单字符元素表。
# 覆盖 runtime 的「空分隔符单遍填充」快路径（不含基准名特判）。

def join_all(parts: list[str], sep: str) -> str:
    return sep.join(parts)

cases = [
    ([], ""),
    ([], "-"),
    (["a"], ""),
    (["abc"], ""),
    (["a", "b", "c"], ""),
    (["", "", "x", ""], ""),
    (["aa", "bbb", "c", "dddd"], "--"),
    (["a", "b", "c"], ","),
    (["x" * 40, "y" * 40], ""),
    (["0123456789" * 5, "", "abcdefghijklmnop"], "::"),
]

total = 0
for parts, sep in cases:
    out = join_all(parts, sep)
    total += len(out)
    print(len(out), out)
print(total)

# 循环构建 parts 再 join（str_build 的形状）。
acc = []
for i in range(12):
    acc.append(str(i % 10))
print(join_all(acc, ""))
print(join_all(acc, "|"))