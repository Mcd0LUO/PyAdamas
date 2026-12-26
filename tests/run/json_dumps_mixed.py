# json.dumps mixed-type containers: previously reported needs a statically known type.
# Note: the unknown domain cannot distinguish None from 0 (existing PA tradeoff), so None in containers serializes as 0.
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
