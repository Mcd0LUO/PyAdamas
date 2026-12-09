# unsupported: object of type 'list[int] | None' has no len()
# 与 narrow_none_reassign.py 同族、但**没有**修的形态：`if not v:` 的假值分支
# 不收窄。Optional 的假值既可能是 None 也可能是空容器，收窄成内层类型会把
# None 的属性/方法调用放行（错值），收窄成 None 又会误杀空容器用法。
# 正确修法需要 falsy 集合层面的流合并（见 docs/type-narrowing.md R12 节）。
def first(d: dict[str, list[int]], k: str) -> int:
    v = d.get(k)
    if not v:
        v = [0]
    return len(v)

print(first({}, 'a'))
