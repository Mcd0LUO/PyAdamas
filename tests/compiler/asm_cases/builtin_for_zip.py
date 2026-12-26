# for x, y in zip(a, b) dual-cursor fast path (no tuple list;
# length is min, orelse/break; list sources).
def f(a: list[int], b: list[str]) -> None:
    for x, y in zip(a, b):
        print(x, y)
    for x, y in zip(a, b):
        if x == 2:
            break
        print(x, y)
    else:
        print("never")

f([1, 2, 3], ["a", "b"])
