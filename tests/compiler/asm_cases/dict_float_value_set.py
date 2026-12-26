# empty dict[str, float] annotation + write + read back (write path ok; read path was not byte-exact).
d: dict[str, float] = {}
d["k"] = 2.5
print(d["k"])
