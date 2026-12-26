# ifexp heap result borrow slot (new_borrow_slot) regression.
# Bug shape: join slot for v: str = xs[i] if cond else "" was not registered in borrow_slots,
# function-exit release_heap_slots loaded/decremented the borrowed value again -> double free/refcount panic.
# This case requires canonical IR/asm byte-identical to stage0 -O0 (asm_cases contract).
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
