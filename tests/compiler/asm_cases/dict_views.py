# dict.items()/keys()/values() materialized as new lists (pa_dict_items/keys/values),
# and sorted(list[tuple]) tuple element descriptor ("t"+count+element descs).
# Note: keys()/values() materialize to list (differs from CPython view repr); only length/elements compared.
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
