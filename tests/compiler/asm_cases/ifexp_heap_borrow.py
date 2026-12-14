# R42：ifexp 堆结果借用槽（new_borrow_slot）回归。
# 缺陷形态：`v: str = xs[i] if cond else ""` 的 join 槽未登记 borrow_slots，
# 函数出口 release_heap_slots 对借用值再发一次 load/dec → 双释放/refcount panic。
# 本用例要求 canonical IR/asm 与 stage0 -O0 逐字节（asm_cases 口径）。
import sys

def pick(xs: list[str], i: int, n: int) -> str:
    v: str = xs[i] if i >= 0 and i < n else ""
    return v

def main() -> int:
    xs: list[str] = ["a" + str(1), "b" + str(2)]
    print(pick(xs, 0, len(xs)))
    print(pick(xs, 5, len(xs)))
    return 0

sys.exit(main())
