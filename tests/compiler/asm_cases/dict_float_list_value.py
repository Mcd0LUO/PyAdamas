# dict[str, list[float]] two-level lookup (raw_ret then index.get).
d: dict[str, list[float]] = {"a": [0.5, 1.5]}
print(d["a"][1])
