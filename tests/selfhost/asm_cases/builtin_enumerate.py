# R60 B13 canonical：enumerate() 表达式形态（pa_enumerate_list[/_start]；
# str/range/list 源的物化、空 list 的 unknown 元素洞、start 参数）。
def f(xs: list[str], s: str) -> None:
    print(list(enumerate(xs)))
    print(list(enumerate(xs, 5)))
    print(list(enumerate(s)))

f(["a", "b"], "xy")
print(list(enumerate([], 5)))
print(list(enumerate(range(3), -1)))
