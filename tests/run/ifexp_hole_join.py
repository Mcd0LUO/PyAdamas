# ifexp 分支 list[T] 与空 list 洞 list[unknown] 统一成 list[T]。
def f(dims=None) -> list[int]:
    sh = [int(x) for x in dims] if dims is not None else []
    return sh


print(f([1, 2]))
print(f())

# --- expect ---
# [1, 2]
# []
