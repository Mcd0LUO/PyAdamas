# R60 B13 canonical：for x, y in zip(a, b) 双游标快路径（不建元组表；
# 长度取 min、orelse/break；list 源）。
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
