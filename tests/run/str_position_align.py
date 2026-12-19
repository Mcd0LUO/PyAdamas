# 码点下标/对齐/制表符：find 命中后复用已知 start（P2 find_utf）、
# center 的奇数余量、expandtabs 的换行列号归零。输出与 CPython 逐字节可比。

s = "中a文b中c"
print(s.find("中"), s.find("中", 1), s.find("文"))
print(s.find("b", -4), s.find("中", -3), s.find("c", -1))
print(s.find("中", 0, 5), s.find("文", 3, 6), s.find("z"))
print(s.find(""), s.find("", 3), s.find("", 99), s.find("中", 9))

# 运行时构造的长串：命中处的码点下标不从头数，走增量。
t = "中" * 200 + "文"
print(t.find("文"), t.find("文", 10), t.find("文", -1), t.find("中", 199), t.find("文", 0, 200))
v = 0
for i in range(200):
    v += t.find("中", i)
print(v)

# 长重复前缀：末字节不同、非零起点及内嵌 NUL。
prefix = "a" * 512
long_s = "x" + prefix + "a" + "\x00"
print(long_s.find(prefix + "b"), long_s.find(prefix + "\x00", 1))

u = "😀x😀"
print(u.find("😀"), u.find("😀", 1), u.find("x"), u.find("😀", -1), u.find("z"))

print(repr("中文".center(3, "·")))
print(repr("中文".center(4, "·")))
print(repr("中文".center(5, "·")))
print(repr("中文".center(6, "·")))
print(repr("中文".center(7, "·")))
print(repr("ab".center(5, "·")))
print(repr("abc".center(6, "-")))
print(repr("中".center(2, "😀")))
print(repr("中".center(3, "😀")))
print(repr("中文".center(2, "·")))
print(repr("中文".center(5)))

print(repr("中\n\t文".expandtabs(4)))
print(repr("中\r\t文".expandtabs(4)))
print(repr("ab\n\tc".expandtabs(4)))
print(repr("\t\n\t".expandtabs(4)))
print(repr("a\r\nb\tc".expandtabs(4)))
print(repr("中文\t\n\t".expandtabs(4)))
print(repr("中\n\t文".expandtabs(0)))
print(repr("中\t文".expandtabs(0)))
print(repr("\n\t".expandtabs(-1)))

# --- expect ---
# 0 4 2
# 3 4 5
# 0 -1 -1
# 0 3 -1 -1
# 200 200 200 199 -1
# 19900
# -1 2
# 0 2 1 2 -1
# '·中文'
# '·中文·'
# '··中文·'
# '··中文··'
# '···中文··'
# '··ab·'
# '-abc--'
# '中😀'
# '😀中😀'
# '中文'
# '  中文 '
# '中\n    文'
# '中\r    文'
# 'ab\n    c'
# '    \n    '
# 'a\r\nb   c'
# '中文  \n    '
# '中\n文'
# '中文'
# '\n'
