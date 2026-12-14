# R59 T-COV B08：未注解 def 的元素类型推导（局部标注 + 算术 -> generator[int]）。


def gen(n: int):
    i: int = n * 2
    yield i
    yield i - 1


def main() -> int:
    s: int = 0
    for x in gen(3):
        s = s + x
    print(s)
    return 0


print(main())
