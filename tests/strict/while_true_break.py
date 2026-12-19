# expect: 'g' may not return a value on all paths
# P1-C4：`while True:` 是无限循环，只有 break / return / raise 能离开。
# 体内直接 break 时仍可能落出循环 → 缺 return 必须继续报。
def g(x: int) -> int:
    while True:
        break

print(g(0))
