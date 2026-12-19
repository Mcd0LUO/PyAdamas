# io.StringIO 迭代（0.952）。
#
# 原来 `for line in io.StringIO(text)` 报 `cannot iterate over 'StringIO'`：
# 降级层只支持「__iter__ 返回内建容器或生成器」，而 CPython 的 IOBase 用
# 「返回 self + __next__ = readline」的经典迭代器协议（见 docs/archive/next-round-plan.md
# §2.7 的方案 A 施工图）。这里把 __iter__ 写成生成器方法止损。
import io

s = io.StringIO('a\nb\nc\n')
for line in s:
    print(line, end='')

# 读到末尾后再迭代不产出（生成器已耗尽，readline 返回空串）
print('done')

# 空串
for line in io.StringIO(''):
    print('never')
print('empty ok')

# 无换行结尾的最后一行也要产出
for line in io.StringIO('xy'):
    print(line)

# --- expect ---
# a
# b
# c
# done
# empty ok
# xy
