# R57 T-COV：dict.items()/keys()/values() 物化为新 list（pa_dict_items/keys/values），
# 与 sorted(list[tuple]) 的 tuple 元素描述串（"t"+元素个数+元素描述）。
# 注：pa 的 keys()/values() 物化为 list（与 CPython 视图 repr 不同），只对长度/元素对拍。
d = {"a": 1, "b": 2}
print(sorted(d.items()))
print(len(d.keys()), len(d.values()), len(d.items()))
ks = d.keys()
for k in ks:
    print(k)
vs = d.values()
for v in vs:
    print(v)
its = d.items()
for it in its:
    print(it[0], it[1])
