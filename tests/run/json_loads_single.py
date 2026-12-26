# json.loads(text) single-arg: dynamic JSON, returns unknown (same as json.parse).
import json
print(json.loads("[1, 2, 3]"))
print(json.loads('{"a": 1}'))
print(json.loads('"hi"'))
print(json.loads("42"))
print(json.loads("true"))

# two-arg extended form (PyAdamas-specific: sample value sets static type) still works
v = json.loads('{"a": 2}', {"": 0})
print(v["a"])

# --- expect ---
# [1, 2, 3]
# {'a': 1}
# hi
# 42
# True
# 2
