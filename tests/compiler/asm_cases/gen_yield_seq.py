# minimal generator subset -- sequential yield + for-gen consumption (canonical IR+asm byte-exact).
# stage0 path: lower_yield/emit_yield + lower_for_gen.


def gen(n: int) -> Generator[int, None, None]:
    yield 1
    yield n
    yield n + 1


def main() -> int:
    total: int = 0
    for x in gen(5):
        total = total + x
    print(total)
    return 0


print(main())
