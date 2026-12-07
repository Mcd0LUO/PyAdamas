# 容器相等比较：一边元素类型未知（list[unknown]）时不能退回指针比较。
#
# 背景（docs/unknown-convergence.md §10.9）：裸容器形参把元素类型收敛成具体类型后，
# 调用方的变量仍可能是 list[unknown] —— 两边元素链不同，降级层原来直接退回
# 指针比较（kNoReg），于是 `x == ['fin']` 恒为 False。
#
# 修复：链不同且一边全 'x' 时，两边都改用 'x' 链 —— runtime 的
# unknown_kind_value_eq 会先判 pa_unknown_is_heap 再按内容比，
# 既不会把整数当指针解引用，也能正确比较堆字符串。
#
# 对拍：python3 tests/run/container_eq_unknown_elem.py 逐字节一致。


def fill_str(log: list) -> None:
    log.append('fin')


def fill_int(log: list) -> None:
    log.append(1)


def main() -> None:
    # 裸 list 变量经裸 list 形参后停在 list[unknown]，与 list[str] 字面量比较。
    a: list = []
    fill_str(a)
    print('str-eq', a == ['fin'])
    print('str-ne', a == ['other'])

    # 同样形状但装的是 int：不能崩，也不能判成相等。
    b: list = []
    fill_int(b)
    print('int-eq', b == ['fin'])

    # 两端都是 unknown 的既有行为保持不变。
    print('both-unknown', [1, 's'] == [1, 's'])
    print('unknown-vs-int', [1, 's'] == [1, 2])

    # typed 路径不受影响。
    c: list[str] = ['fin']
    print('typed', c == ['fin'])


main()

# --- expect ---
# str-eq True
# str-ne False
# int-eq False
# both-unknown True
# unknown-vs-int False
# typed True
