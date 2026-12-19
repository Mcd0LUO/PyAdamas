# expect: 'g' may not return a value on all paths
# P1-C4：`while 1:`（常量真）同理；break 藏在 if 里也仍会离开外层循环。
def g(x: int) -> int:
    while 1:
        if x > 0:
            break

print(g(1))
