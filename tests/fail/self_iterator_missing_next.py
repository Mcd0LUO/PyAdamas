# expect: unsupported: list(BadIterator)
# __iter__ 返回 self 但缺少 __next__ 时，list/tuple 经典迭代器收集路径
# 不能把它当作生成器或内建容器处理。
class BadIterator:
    def __iter__(self):
        return self


print(list(BadIterator()))
