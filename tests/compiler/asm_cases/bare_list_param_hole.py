# R56 covunk：裸 list 注解的形参/返回洞按调用点证据填充（stage0 fill_holes）。
# 单类型收敛 → list[int]；返回洞由函数体 return 表达式定型。
def total(xs: list) -> int:
    s = 0
    for x in xs:
        s = s + x
    return s

def ordered(xs: list) -> list:
    return sorted(xs)

def first_len(xs: list) -> int:
    return len(xs)

data: list[int] = [1, 2, 3, 4]
print(total(data))
zeros: list[int] = [0, 3, 1, 2]
print(ordered(zeros))
nums: list[int] = [1, 2]
words: list[str] = ["a", "b", "c"]
print(first_len(nums), first_len(words))
