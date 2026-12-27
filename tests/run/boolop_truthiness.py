# and/or truthiness must be judged by each operand's own type. It used to reload from the result slot by its joined type
# (often unknown) before testing truth, and gen_branch for unknown only did cmpq $0:
# empty str/list/dict are **non-zero** heap pointers and were treated as true, so "" or 5 returned "".

def str_or(s: str) -> None:
    print(s or 5)

def list_or(xs: list[int]) -> None:
    print(xs or 7)

def dict_or(d: dict[int, int]) -> None:
    print(d or 8)

str_or("")
str_or("a")
list_or([])
list_or([2])
dict_or({})
print("" or 5)
print([] or 7)
print({} or 9)
print("x" and 5)
print([1] and 7)
print("" or "z")
print([] or [4])
# --- expect ---
# 5
# a
# 7
# [2]
# 8
# 5
# 7
# 9
# 5
# 7
# z
# [4]
