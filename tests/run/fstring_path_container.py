"""f-string 的 Path/容器格式化 + open() 的 unknown 路径（R21 selfhost10）。

覆盖：
  - f"{path}"（pathlib.Path）：CPython 走 str(path)，取底层路径串；
  - f"{list/dict/set/bytes}"：str(x) = repr(x)（运行期探针 repr / 静态专用入口）；
  - open(<unknown 域路径>)：argparse 的 Namespace 属性是动态的，open 的路径
    静态类型 unknown；运行期按 str/Path 探针取路径（pa_any_path_str）。
"""

import os
from pathlib import Path


def main() -> None:
    p = Path("tools/x.py")
    print(f"path={p}")
    print(f"path2={p.parent}")
    kk = ["env", "macro"]
    print(f"list={kk}")
    d = {"a": 1, "b": 2}
    print(f"dict={d}")
    st = {"x"}
    print(f"set={st}")
    b = b"ab"
    print(f"bytes={b}")
    empty: list[str] = []
    print(f"empty={empty}")
    n = 3
    print(f"n={n} p2={p.name}")
    # open(unknown)：模拟 argparse 的 Namespace 属性（静态 unknown 域）。
    tmp = f"/tmp/pa_open_any_path_{os.getpid()}.txt"
    path: object = tmp
    with open(path, "w", encoding="utf-8") as f:
        f.write("hello\n")
    with open(path, "r", encoding="utf-8") as f:
        print(f.read().strip())
    os.remove(tmp)


main()

# --- expect ---
# path=tools/x.py
# path2=tools
# list=['env', 'macro']
# dict={'a': 1, 'b': 2}
# set={'x'}
# bytes=b'ab'
# empty=[]
# n=3 p2=x.py
# hello
