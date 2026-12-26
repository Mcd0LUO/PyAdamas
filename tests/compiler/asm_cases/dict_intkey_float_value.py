# dict[int, float] subscript read (non-str key uses generic pa_dict_get, same raw_ret path).
d: dict[int, float] = {3: 0.5, 4: 1.5}
print(d[3] + d[4])
