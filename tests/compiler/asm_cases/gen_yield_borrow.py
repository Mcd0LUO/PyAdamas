# R59 T-COV B08：生成器对象先绑定再迭代（借用序列的循环期引用口径）。


def gen(n: int) -> Generator[int, None, None]:
    yield n
    yield n + 1


def main() -> int:
    g = gen(10)
    s: int = 0
    for x in g:
        s = s + x
    print(s)
    return 0


print(main())
