# expect: zip() cannot iterate over 'Box'
# zip() 曾把类实例当 list 指针传给运行期 → 编译通过、运行期 SIGSEGV（0.952 修）。
# 现在照 enumerate() 的口径加白名单，给清晰编译错误。
class Box:
    def __init__(self) -> None:
        self.xs: list[int] = [1, 2]

for a, b in zip(Box(), [3, 4]):
    print(a, b)
