# R59 T-COV B08：非 Generator 注解（-> int）的生成器：元素类型由 yield 推导。


def gen(n: int) -> int:
    yield n
    yield n + 1


def main() -> int:
    s: int = 0
    for x in gen(3):
        s = s + x
    print(s)
    return 0


print(main())
