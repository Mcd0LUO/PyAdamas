# R60 B13 canonical：for i, v in enumerate(xs) 直取快路径（不物化元组表；
# list/str 源、orelse 与 break）。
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
