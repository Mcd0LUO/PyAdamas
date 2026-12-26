# enumerate() expression form (pa_enumerate_list[/_start];
# str/range/list source materialization, empty-list unknown element hole, start arg).
def f(xs: list[str], s: str) -> None:
    print(list(enumerate(xs)))
    print(list(enumerate(xs, 5)))
    print(list(enumerate(s)))

f(["a", "b"], "xy")
print(list(enumerate([], 5)))
print(list(enumerate(range(3), -1)))
