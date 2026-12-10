# dataclass_asdict.py —— dataclasses.asdict 编译期字段展开（R20）。
# @dataclass 是编译期展开（字段表在 ClassInfo 里）；asdict 同样在降级期按
# 实参静态类型生成字段字典（复用 vars() 的路径），与 CPython 3.14 逐字节一致。
# v1 范围：浅层字段字典（不做 CPython 的深拷贝/嵌套 dataclass 递归）。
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
    # 模块属性形态与 from-import 同一路径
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
