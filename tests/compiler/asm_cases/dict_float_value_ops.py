# dict[str, float] in / len / comparison mix.
d: dict[str, float] = {"a": 1.5}
print("a" in d, len(d), d["a"] > 1.0)
