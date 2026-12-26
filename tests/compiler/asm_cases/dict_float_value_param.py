# dict[str, float] parameter + subscript read (stage0 pa_dict_get returns a %rax machine word;
# float dst must move the bit pattern to %xmm0 before a float store; asm previously stored via movq).
def total(d: dict[str, float]) -> float:
    s: float = 0.0
    for k in d:
        s = s + d[k]
    return s

d: dict[str, float] = {"a": 1.5, "b": 2.5}
print(total(d))
