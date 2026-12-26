# expect: unsupported: isolated go cannot transfer list[int]
# pyadamas: vt-isolate
def f(xs: list[int]) -> None:
    print(len(xs))

h = go f([1, 2, 3])
join(h)
