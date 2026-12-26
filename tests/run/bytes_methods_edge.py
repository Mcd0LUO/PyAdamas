# bytes 方法与查找边界（-O2 档 P0 新增：bytes_isascii_rindex 同族，
# historical design notes §5）。
#
# 历史形态：pa -O2 档把 b"\xff".isascii() 折成 True（静默错值）、rindex 边界
# 参数处理错。覆盖 isascii 的高位字节、rindex 的 start/end 子区间、缺失子串
# 的 ValueError、find 的 -1 语义。输出与 CPython 3.14 逐字节一致。

print(b"ab".isascii())
print(b"\xff".isascii())
print(b"abcabc".rindex(b"b"))
print(b"abc".rindex(b"b", 0, 2))
try:
    b"abc".rindex(b"z")
except ValueError:
    print("ValueError")
print(b"abc".find(b"c"), b"abc".find(b"z"))

# --- expect ---
# True
# False
# 4
# 1
# ValueError
# 2 -1
