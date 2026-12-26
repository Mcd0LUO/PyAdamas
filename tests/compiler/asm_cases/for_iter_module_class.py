# pure Python module class iteration (io.StringIO __iter__ returns self + __next__ = readline)
import io

s = io.StringIO('a\nb\n')
for line in s:
    print(line, end='')

for line in io.StringIO('xy'):
    print(line)
