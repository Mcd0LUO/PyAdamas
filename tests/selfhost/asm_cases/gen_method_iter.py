# R60：方法级生成器（__iter__ 为 resume+创建包装双函数槽，vtable 指向包装）
class Box:
    def __init__(self, n: int) -> None:
        self.n: int = n

    def __iter__(self):
        for i in range(self.n):
            yield i * i

b: Box = Box(4)
for v in b:
    print(v)
