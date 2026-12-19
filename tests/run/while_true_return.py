# 返回路径分析（P1-C4）：`while True:` / `while 1:` 是常量真条件，控制流不会
# 「落出」循环；只有 break / return / raise 能离开。
# 内层循环的 break 只离开内层，不能算到外层 `while True:` 头上
# （bench/compare/fannkuch.py 就是这个形态，旧实现误报漏 return）。
# 反例见 tests/strict/while_true_break*.py。


def first_return(n: int) -> int:
    i = 0
    while True:
        if i >= n:
            return i
        i += 1


def fannkuch_shape(n: int) -> tuple:
    # 外层 while True 里嵌 `while True: ... return/break`：与 fannkuch 同形。
    i = 0
    total = 0
    while True:
        i += 1
        j = 0
        while True:
            if i >= n:
                return total, i
            if j == 0:
                break
            j += 1
        total += i


def while_one() -> int:
    while 1:
        return 42


def break_then_return(n: int) -> int:
    # 有 break 的 while True 不是无限循环，循环后的 return 才是出口。
    i = 0
    while True:
        i += 1
        if i >= n:
            break
    return i


print(first_return(4))
total, i = fannkuch_shape(5)
print(total, i)
print(while_one())
print(break_then_return(3))
# --- expect ---
# 4
# 10 5
# 42
# 3
