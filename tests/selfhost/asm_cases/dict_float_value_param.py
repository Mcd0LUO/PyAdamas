# R47 P0：dict[str, float] 形参 + 下标读（stage0 pa_dict_get 返回 %rax 机器字，
# float dst 要按位模式搬到 %xmm0 再浮点落位；此前 asm 走 movq 直落槽不逐字节）。
def total(d: dict[str, float]) -> float:
    s: float = 0.0
    for k in d:
        s = s + d[k]
    return s

d: dict[str, float] = {"a": 1.5, "b": 2.5}
print(total(d))
