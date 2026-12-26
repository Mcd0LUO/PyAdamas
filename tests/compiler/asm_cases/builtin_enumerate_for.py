# for i, v in enumerate(xs) direct fast path (no tuple list materialized;
# list/str sources, orelse and break).
def f(xs: list[int], s: str) -> None:
    for i, v in enumerate(xs):
        print(i, v)
    for i, ch in enumerate(s):
        if ch == "b":
            break
        print(i, ch)
    for i, v in enumerate(xs):
        print("never", i, v)
    else:
        print("done")

f([7, 8], "abc")
