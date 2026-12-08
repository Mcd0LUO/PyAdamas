# json.dumps 混合类型容器（0.954）：此前报 needs a statically known type。
# 注意：unknown 域无法区分 None 与 0（PA 既有取舍），故容器内的 None 序列化为 0。
import json

print(json.dumps({"a": 1, "b": "x"}))
print(json.dumps({"a": [1, 2]}))
print(json.dumps({"a": None}))
print(json.dumps({"k": {"x": 1, "y": "s"}}))
print(json.dumps({"n": 3.5, "m": 2.0}))

# --- expect ---
# {"a": 1, "b": "x"}
# {"a": [1, 2]}
# {"a": null}
# {"k": {"x": 1, "y": "s"}}
# {"n": 3.5, "m": 2.0}
