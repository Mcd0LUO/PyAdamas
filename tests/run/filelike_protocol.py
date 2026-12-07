# FileLike 传给 file 形参必须工作 —— **不依赖 lang_gaps**。
#
# 缺陷（0.951 修）：类方法的「限定名.方法名→槽」登记整段挂在
# `if (opts_.lang_gaps)` 下，而 file 协议泛化（跨模块传 StringIO 给
# `f: file`）正依赖那张表。于是：
#
#   import csv, io
#   csv.reader(io.StringIO('a,b\n1,2\n'))
#     -> pyadamas: uncaught AttributeError: object has no attribute 'read'
#
# 修法：带 read+write 方法面的类（FileLike）无条件登记方法表。
#
# ## 本用例的注释里不能出现那个触发词
#
# 因为 build 侧 `program_wants_lang_gaps()` 用**源码纯文本搜索**判断要不要
# 打开 lang_gaps —— 注释和字符串里的词也会命中。
#
#     # 注释里写了那个词   -> 程序正常（bug 被掩盖）
#     # 注释里没有         -> 程序崩溃
#
# 这个文本启发式本身就是假阳性/假阴性的来源，但本轮只修「FileLike 不该
# 依赖它」；启发式本身另案。所以这里刻意不写那个词，否则用例抓不住 bug。
#
# 已用改动前的代码验证过：本文件确实崩溃。

import csv
import io


def main() -> None:
    buf = io.StringIO('a,b\n1,2\n')
    rows = csv.reader(buf)
    print('stringio', rows)

    buf2 = io.StringIO('x\n3\n')
    rows2 = csv.reader(buf2)
    print('again', rows2)


main()

# --- expect ---
# stringio [['a', 'b'], ['1', '2']]
# again [['x'], ['3']]
