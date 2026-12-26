# Dynamic unknown/object domain must preserve None tag and integer 0:
# dict get, generator next defaults and object pass-through must not confuse them.
# Optional[int] shares the pa_dyn_none() singleton with dynamic domain;
# Optional[bool]/Optional[float] still use False/0.0 sentinels;
# boundary diagnostics writing unknown into numeric Optional slots covered by optional_dynamic_numeric_boundary_diagnostic.py.


def ident(value: object) -> object:
    return value


def dict_value(d: dict[str, int], key: str):
    return d.get(key)


def gen_values(values: list[int]):
    for value in values:
        yield value


def next_value(values: list[int], default: object):
    return next(gen_values(values), default)


none_value = ident(None)
zero_value = ident(0)
print("object-none", none_value, none_value is None, none_value == 0)
print("object-zero", zero_value, zero_value is None, zero_value == 0)

data: dict[str, int] = {"zero": 0}
hit_zero = dict_value(data, "zero")
missing = dict_value(data, "missing")
print("dict-zero", hit_zero, hit_zero is None, hit_zero == 0)
print("dict-missing", missing, missing is None, missing == 0)

next_zero = next_value([0], None)
next_missing = next_value([], None)
print("next-zero", next_zero, next_zero is None, next_zero == 0)
print("next-missing", next_missing, next_missing is None, next_missing == 0)

# --- expect ---
# object-none None True False
# object-zero 0 False True
# dict-zero 0 False True
# dict-missing None True False
# next-zero 0 False True
# next-missing None True False
