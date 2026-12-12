# R59 T-COV B08：堆元素生成器（yield str → 挂起值 rc_inc；for-gen 元素按 str 口径）。


def words() -> Generator[str, None, None]:
    yield "a"
    yield "b" + "c"


def main() -> int:
    total: int = 0
    for w in words():
        total = total + len(w)
    print(total)
    return 0


print(main())
