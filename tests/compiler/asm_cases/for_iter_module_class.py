# 纯 Python 模块类迭代（io.StringIO 的 __iter__ 返回 self + __next__ = readline）
import io

s = io.StringIO('a\nb\n')
for line in s:
    print(line, end='')

for line in io.StringIO('xy'):
    print(line)
