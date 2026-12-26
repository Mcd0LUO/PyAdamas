# Early return inside loop releases slot (fix for missing dec on early return).
# Trigger shape: explicit object slot's first assignment is in loop body, source order after the early return --
# single-pass lowering emits the return's exit release before the slot's slot_owned is set,
# while from the 2nd iteration the slot holds a heap value retained in the previous iteration, leaking a reference forever.
def relay(x: object) -> object:
    return x


def early(n: int, stop: bool) -> int:
    for i in range(n):
        if i > 0 and stop:
            return 1
        cur: object = relay("value-" + str(i))
        if cur == "value-9":
            return 2
    return 0


def raises(n: int, stop: bool) -> str:
    out: str = "-"
    for i in range(n):
        if i > 0 and stop:
            raise ValueError("early")
        cur: object = relay("item-" + str(i))
        out = str(cur)
    return out


print(early(0, True))
print(early(3, True))
print(early(3, False))
print(raises(0, True))
print(raises(2, False))
try:
    raises(3, True)
except ValueError as e:
    print("caught", e)
# --- expect ---
# 0
# 1
# 0
# -
# item-1
# caught early
