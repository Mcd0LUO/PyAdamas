# Optional 类型的隐式转换：源侧与**目标侧**都必须剥壳后做数值/堆转换。
#
# 缺陷（0.951 修）：`assignable` 有一条「反向放宽」（Optional[T] 当 T 用不报错），
# 但降级层 `coerce()` 拿到的静态类型仍是 Optional，不命中任何具体分支 →
# 直通、零转换。两个方向都漏：
#   源侧：`o: int|None = 3; x: float = o` → int 位模式落进 float 槽（1.5e-323）
#   目标侧：`x: float|None = 1` → 同样是 5e-324
# 更严重的堆类型：`x: big|None = 3` / `x: complex|None = 2` 会把裸整数当对象
# 指针存进堆类型槽，print 时解引用 → SIGSEGV（三档全崩）。
#
# 对拍：python3 tests/run/optional_numeric_convert.py 逐字节一致。


def take_float(x: float) -> float:
    return x * 2.0


def take_big(x: big) -> str:
    return str(x)


def main() -> None:
    # 源侧 Optional[int] → float 形参
    o: int | None = 3
    print('src->arg', take_float(o))

    # 源侧 Optional[int] → float 变量
    x: float = o
    print('src->var', x)

    # 目标侧 Optional[float] ← int
    y: float | None = 1
    print('tgt-opt', y)

    # 目标侧 Optional[big] ← int（修复前段错误）
    z: big | None = 3
    print('tgt-big', z)
    print('tgt-big-arg', take_big(z))

    # 目标侧 Optional[complex] ← int（修复前段错误）
    c: complex | None = 2
    print('tgt-complex', c)

    # None 赋值仍然合法（不能被剥壳逻辑误伤）
    n: float | None = None
    print('none-ok', n is None)


main()

# --- expect ---
# src->arg 6.0
# src->var 3.0
# tgt-opt 1.0
# tgt-big 3
# tgt-big-arg 3
# tgt-complex (2+0j)
# none-ok True
