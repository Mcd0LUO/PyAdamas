# path-like 协议（0.951）：Path 能当 str 用，且**不能**把 Path 指针当字符串读。
#
# 缺陷一（崩溃）：`Path('/a').joinpath(Path('b'))` → **SIGSEGV（exit 139）**。
#   pysig 把 `other` 声明成 `object`（unknown），降级 `coerce(arg, unknown, str)`
#   对 unknown→str 是**直通**，于是 Path 对象的指针被当 PyAdamasStr* 读长度/数据
#   → 越界。relative_to(Path) 同因。
#
# 缺陷二（编译不过）：`open(Path(...))` / `os.path.exists(Path(...))` 全部
#   报「expects 'str', got 'pathlib.Path'」—— 而这是 pathlib 最基本的用法
#   （CPython 的 open/os.path 都走 os.fspath）。
#
# 修法：
#   1) `assignable(str, Path)` = true（path-like 协议，join.h）；
#   2) `coerce` 加 **Path→str 实际转换**（走 pa_path_str）—— 只放宽 assignable
#      不转换就是缺陷一那个段错误；
#   3) joinpath/relative_to 的 `object` 形参走运行期探针 `pa_any_path_str`
#      （str 原样 / Path 取内部串 / 其它 TypeError）；
#   4) open() 的两道门（类型检查 + 降级）都接受 Path 并转成 str。

from pathlib import Path
from os.path import exists, isdir, join, basename

p = Path('/tmp')
print(exists(p))
print(isdir(p))
print(join(p, 'x'))

q = Path('/a')
print(q.joinpath(Path('b')))
print(q.joinpath('b'))
print(str(q.joinpath('b')))
print(Path('/a/b.txt').relative_to(Path('/a')))
print(basename(Path('/x/y.txt')))

# open 收 Path（写 + 读）
f = open(Path('/tmp/pya_pathlike_test.txt'), 'w')
f.write('hi')
f.close()
print(open(Path('/tmp/pya_pathlike_test.txt')).read())

# 运行期探针的类型错误要是**可捕获的 TypeError**，不是段错误。
# （文案与 CPython 的 `argument should be a str or an os.PathLike object...`
#   不同 —— 我们只说核心事实；这里断言的是「可捕获」而非逐字一致。）
try:
    q.joinpath(123)
except TypeError as e:
    print('TypeError:', e)

# --- expect ---
# True
# True
# /tmp/x
# /a/b
# /a/b
# /a/b
# b.txt
# y.txt
# hi
# TypeError: expected str or Path object
