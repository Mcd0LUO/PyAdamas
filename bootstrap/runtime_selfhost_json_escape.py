# CPython oracle for P2-07 JSON string escaping (ensure_ascii True and False).
import json

samples: list[str] = [
    "",
    "hello world",
    'quote " and backslash \\',
    "ctrl \b\f\n\r\t\x00\x01\x1f\x7f",
    "caf\u00e9 \u4e2d\u6587 \U0001f642",
    "mix \"\n\u007f\u00e9\U0001f680\\",
]
for s in samples:
    print(json.dumps(s, ensure_ascii=True))
    print(json.dumps(s, ensure_ascii=False))
obj: dict[str, int] = {"b": 2, "a": 1}
print(json.dumps(obj, sort_keys=True, indent=2))
print(json.dumps({"k": "caf\u00e9 \n\t\"\\"}, ensure_ascii=True))
print(json.dumps({"k": "caf\u00e9 \n\t\"\\"}, ensure_ascii=False))
print(json.dumps([1, 2, 3], separators=(",", ":")))
