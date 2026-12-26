# list(range(...)) materialization + loop consumption.
def total(n: int) -> int:
    xs: list[int] = list(range(n))
    s: int = 0
    for x in xs:
        s += x
    return s


print(total(5))
print(list(range(2, 12, 3)))
print(len(list(range(7))))

# --- expect ---
# 10
# [2, 5, 8, 11]
# 7
