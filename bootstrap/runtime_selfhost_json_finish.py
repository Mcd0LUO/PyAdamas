import json

print(json.loads('{"a": [1, 2], "b": "x"}'))
print(json.dumps({"a": [1, 2], "b": "x"}))
print(json.dumps([True, False, None, 2.5]))
