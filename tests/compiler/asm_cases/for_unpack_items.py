def dict_total(d: dict[str, int]) -> int:
    total: int = 0
    for k, v in d.items():
        total = total + v
    return total

def keys_join(d: dict[str, int]) -> str:
    out: str = ""
    for k in d.keys():
        out = out + k
    return out

def values_sum(d: dict[str, int]) -> int:
    s: int = 0
    for v in d.values():
        s = s + v
    return s

print(dict_total({"a": 1, "b": 2}))
print(keys_join({"a": 1, "b": 2}))
print(values_sum({"a": 3, "b": 4}))
