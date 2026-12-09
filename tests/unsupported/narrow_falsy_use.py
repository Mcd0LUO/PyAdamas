# unsupported: object of type 'list[int] | None' has no len()
# 与 tests/run/narrow_falsy_reassign.py 同族、但**没有**修的形态：假值分支里
# 不赋值、直接把 Optional 当容器用（`if not v: v.append(1)`）。v 可能是 None，
# 静态上不能把 T|None 收窄成 T（收窄会放行 None 的方法调用 → 运行期错值）。
# R13 的赋值即定型（PYADAMAS_NARROW_FALSY）只覆盖「分支内赋值」的形状。
def add_one(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if not v:
        v.append(1)
    return len(v)


print(add_one({}, 'a'))
