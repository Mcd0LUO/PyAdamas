# R47 P0b：dict[unknown, unknown] 形参/局部（裸 dict 注解、无注解空 dict）。
def count(m: dict) -> int:
    return len(m)

def local_empty() -> int:
    d = {}
    return len(d)

d = {}
print(count(d), local_empty(), len(d))
