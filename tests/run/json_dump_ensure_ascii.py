# json_dump_ensure_ascii.py -- ensure_ascii for json.dump / json.dumps.
# Heterogeneous values (dynamic path) had no ensure_ascii semantics: now they escape by CPython rules consistently with the
# homogeneous (static descriptor) path; json.dump also really works on dynamic values.
import json


def main() -> int:
    course = {"name": "语文", "score": 90}
    print(json.dumps(course))
    print(json.dumps(course, ensure_ascii=False))
    mixed = {"名字": "值", "n": 3, "l": [1, "x", {"k": 2}, [3, 4]]}
    print(json.dumps(mixed, ensure_ascii=False, indent=2))
    print(json.dumps(mixed, indent=1))
    print(json.dumps(mixed, ensure_ascii=True))
    with open("/tmp/r20_dump_ascii.json", "w") as f:
        json.dump(mixed, f, ensure_ascii=False, indent=2)
    with open("/tmp/r20_dump_ascii.json") as f:
        print(f.read())
    with open("/tmp/r20_dump_ascii2.json", "w") as f:
        json.dump(mixed, f, indent=1)
    with open("/tmp/r20_dump_ascii2.json") as f:
        print(f.read())
    return 0


main()
# --- expect ---
# {"name": "\u8bed\u6587", "score": 90}
# {"name": "语文", "score": 90}
# {
#   "名字": "值",
#   "n": 3,
#   "l": [
#     1,
#     "x",
#     {
#       "k": 2
#     },
#     [
#       3,
#       4
#     ]
#   ]
# }
# {
#  "\u540d\u5b57": "\u503c",
#  "n": 3,
#  "l": [
#   1,
#   "x",
#   {
#    "k": 2
#   },
#   [
#    3,
#    4
#   ]
#  ]
# }
# {"\u540d\u5b57": "\u503c", "n": 3, "l": [1, "x", {"k": 2}, [3, 4]]}
# {
#   "名字": "值",
#   "n": 3,
#   "l": [
#     1,
#     "x",
#     {
#       "k": 2
#     },
#     [
#       3,
#       4
#     ]
#   ]
# }
# {
#  "\u540d\u5b57": "\u503c",
#  "n": 3,
#  "l": [
#   1,
#   "x",
#   {
#    "k": 2
#   },
#   [
#    3,
#    4
#   ]
#  ]
# }
