# json.loads(text) 单参（0.952）：动态 JSON，返回 unknown（同 json.parse）。
import json
print(json.loads("[1, 2, 3]"))
print(json.loads('{"a": 1}'))
print(json.loads('"hi"'))
print(json.loads("42"))
print(json.loads("true"))

# 两参扩展形态（PyAdamas 特有：样例值换静态类型）仍然可用
v = json.loads('{"a": 2}', {"": 0})
print(v["a"])

# --- expect ---
# [1, 2, 3]
# {'a': 1}
# hi
# 42
# True
# 2
