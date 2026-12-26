"""f-string Path/container formatting + open() unknown path.

Covers:
  - f"{path}" (pathlib.Path): CPython uses str(path), takes underlying path string;
  - f"{list/dict/set/bytes}": str(x) = repr(x) (runtime repr probe / static dedicated entry);
  - open(<unknown-domain path>): argparse Namespace attrs are dynamic, open path has
    static type unknown; runtime takes path via str/Path probe (pa_any_path_str).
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
    # open(unknown): simulate argparse Namespace attr (static unknown domain).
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
