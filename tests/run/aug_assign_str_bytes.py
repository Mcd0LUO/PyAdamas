# 增量赋值（+= / *=）在 str / bytes 上的语义：必须是 `s = s * n` 而不是原地。
#
# 缺陷（0.951 修）：`lower_aug_assign` 对 list/set/dict/tuple 都有显式分派，
# 唯独 str/bytes 没有 —— 落到末尾的通用 `IrOp::Bin`，而后端 gen_bin 对
# Str/Bytes 只支持 Add，其它操作符走 `line("# unsupported string operator")`，
# **一条指令都不发射**却照样用 dst → 垃圾指针 → print 解引用段错误：
#     s = 'ab'; s *= 2; print(s)   → check/build 全绿，运行时 SIGSEGV
#     bytes 同病。非增量形式 `s = s * 2` 走 expr_ops 的 StrRepeat，一直正常。
#
# 对拍：python3 tests/run/aug_assign_str_bytes.py 逐字节一致。


def main() -> None:
    s = 'ab'
    s += 'cd'
    print(s)
    s *= 3
    print(s)

    b = b'xy'
    b += b'z'
    print(b)
    b *= 2
    print(b)

    # 空串 / 零次重复的边界。
    empty = ''
    empty *= 5
    print(repr(empty))
    one = 'q'
    one *= 0
    print(repr(one))

    # 单字符与非 ASCII。
    cjk = '中'
    cjk *= 3
    print(cjk)
    print(len(cjk))


main()

# --- expect ---
# abcd
# abcdabcdabcd
# b'xyz'
# b'xyzxyz'
# ''
# ''
# 中中中
# 3
