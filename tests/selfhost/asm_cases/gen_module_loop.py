# R59 T-COV B08：模块级 for-gen（循环目标是模块全局，函数表下标口径）。


def gen(n: int) -> Generator[int, None, None]:
    yield n
    yield n * 2


for x in gen(3):
    print(x)
