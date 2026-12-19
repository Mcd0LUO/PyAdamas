# Path 归一化（0.952）。
#
# CPython 在构造 `Path(...)` 时就按 PurePosixPath 归一化：折叠连续 '/'、丢掉 '.'
# 组件、去掉结尾 '/'，但**不解析** '..'。原来 PyAdamas 直接存原串 —— `Path('a//b')`
# 打印 `a//b`，是能跑但输出错的静默偏差。
#
# 另外 `Path('a') / '/b'` 原来得到 `a/b`（CPython 是 `/b`，右侧绝对时替换）。
from pathlib import Path

print(Path('a//b'))
print(Path('a/./b'))
print(Path('a/'))
print(Path('.'))
print(Path('/'))
print(Path(''))

# '..' 不解析
print(Path('/a/../b'))
print(Path('a/../../b'))

# 拼接
print(Path('a') / 'b')
print(Path('a') / '/b')
print(str(Path('a') / 'b' / 'c'))

# 属性仍正常
print(Path('/a/b').name, Path('/a/b').parent)
print(Path('x.txt').suffix, Path('x.txt').stem)

# --- expect ---
# a/b
# a/b
# a
# .
# /
# .
# /a/../b
# a/../../b
# a/b
# /b
# a/b/c
# b /a
# .txt x
