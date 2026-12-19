# T-COV B08：生成器最小子集——顺序 yield + for-gen 消费（canonical IR+asm 逐字节）。
# stage0 路径：cpp-final:src/lower/gen.cpp lower_yield/emit_yield + gen_for.cpp lower_for_gen。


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
