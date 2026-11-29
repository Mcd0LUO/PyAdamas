# expect: 隔离模式
# pyadamas: vt-isolate
def f(xs: list[int]) -> None:
    print(len(xs))

h = go f([1, 2, 3])
join(h)
