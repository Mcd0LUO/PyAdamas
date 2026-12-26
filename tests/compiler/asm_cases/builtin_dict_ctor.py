# builtin dict()/dict(d) -- empty dict construction (pa_dict_new, same as dict literal)
# and dict(other) shallow copy (pa_dict_copy, result type from argument).
d = {"a": 1, "b": 2}
e = dict(d)
e["c"] = 3
print(len(d), len(e))
print(e["a"], e["b"])
empty: dict[str, int] = dict()
print(len(empty))
print(dict())
print(e)
