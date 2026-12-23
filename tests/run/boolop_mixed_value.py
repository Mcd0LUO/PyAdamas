# Regression: mixed-type BoolOp operands (bool/int short-circuit values merged
# with list/str pointers in legacy chains and unknown result slots).
def pick(flag: bool, xs: list[int]) -> str:
    if flag and not (not flag) and xs and len(xs) > 0:
        return "full"
    if flag or xs or flag:
        return "or-true"
    return "empty"


def main() -> None:
    cases: list[tuple[bool, list[int]]] = [
        (False, []),
        (False, [0]),
        (True, []),
        (True, [0]),
        (True, [1, 2]),
    ]
    for flag, xs in cases:
        v: object = flag and xs and len(xs) > 0
        w: object = xs or flag
        chosen: list[int] = xs or [9]
        print(flag, len(xs), bool(v), bool(w), len(chosen), pick(flag, xs))

    for s in ["", "ab"]:
        r: object = s and len(s)
        q: object = len(s) and s
        print("str", s, repr(s), bool(r), repr(q), s or "fallback", len(s) and "nonempty")


if __name__ == "__main__":
    main()

# --- expect ---
# False 0 False False 1 empty
# False 1 False True 1 or-true
# True 0 False True 1 or-true
# True 1 True True 1 full
# True 2 True True 2 full
# str  '' False 0 fallback 0
# str ab 'ab' True 'ab' ab nonempty
