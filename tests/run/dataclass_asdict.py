# dataclass_asdict.py -- dataclasses.asdict compile-time field expansion.
# @dataclass is a compile-time expansion (field table in ClassInfo); asdict likewise generates a field dict at
# lowering time from the static type of the argument (reusing the vars() path), byte-identical with CPython 3.14.
# v1 scope: shallow field dict (no CPython deep copy / nested dataclass recursion).
from dataclasses import dataclass, asdict
import dataclasses
import json

@dataclass(frozen=True)
class Entry:
    name: str
    kind: str
    default: str
    doc: str

@dataclass
class Pair:
    left: int
    right: int

def main() -> int:
    entries = [
        Entry("PYADAMAS_A", "env", "1", "文档甲"),
        Entry("PYADAMAS_B", "macro", "0", "-"),
    ]
    payload = {
        "schema": "pyadamas-config-registry",
        "version": 1,
        "entry_count": len(entries),
        "entries": [asdict(e) for e in entries],
    }
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    d = asdict(entries[0])
    print(len(d))
    print(sorted(d.keys()))
    print(d["name"], d["doc"])
    # Module attribute form and from-import take the same path
    q = dataclasses.asdict(Pair(3, 4))
    print(q["left"] + q["right"])
    print(sorted(q.keys()))
    return 0

main()
# --- expect ---
# {
#   "schema": "pyadamas-config-registry",
#   "version": 1,
#   "entry_count": 2,
#   "entries": [
#     {
#       "name": "PYADAMAS_A",
#       "kind": "env",
#       "default": "1",
#       "doc": "文档甲"
#     },
#     {
#       "name": "PYADAMAS_B",
#       "kind": "macro",
#       "default": "0",
#       "doc": "-"
#     }
#   ]
# }
# 4
# ['default', 'doc', 'kind', 'name']
# PYADAMAS_A 文档甲
# 7
# ['left', 'right']
