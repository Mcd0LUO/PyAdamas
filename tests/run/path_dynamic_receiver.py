"""R22：Path 作值 + 动态接收者的原生属性/位置方法/关键字方法。

动态接收者指静态类型是 unknown 的表达式（argparse 的 type=Path 解析结果）：
  * 属性 .parent/.name 走运行期原生属性表（pa_dyn_get_attr 的 Path 分支）；
  * 位置方法 .is_file() 走原生位置方法表（pa_dyn_resolve_site 的 Path 分支）；
  * 关键字方法 .mkdir(parents=…)/.write_text(encoding=…)/.read_text(encoding=…)
    走运行期关键字绑定（pa_dyn_call_kw）。
Path 作值：type=Path 传入 argparse、赋值给变量后间接调用、容器存储与排序；
Path 族排序按 CPython PurePath 口径（_parts 元组字典序，不是整串比较）。

边界（不写进本用例）：用户类实例的动态关键字调用在 pyadamas 里按清晰
TypeError 拒绝（运行期名字表没有形参名；CPython 会正常调用）；Path 等原生
种类才支持关键字绑定。
"""
import shutil
import tempfile
from argparse import ArgumentParser
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    # 用例里有硬编码 /tmp/./r22_probe/... 的对照路径（排序期望依赖同一 /tmp 前缀）；
    # 显式 dir="/tmp" 避免外部 TMPDIR（如 CI/夜间的 build/tmp）改变排序期望。
    base = tempfile.mkdtemp(prefix="r22_probe_", dir="/tmp")
    ap = ArgumentParser(prog="r22probe")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv if argv is not None else ["--out", base + "/a/b/c.txt"])
    # 动态接收者：args.out 静态类型 unknown，运行期是 Path。
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("hello\n", encoding="utf-8")
    print(args.out.read_text(encoding="utf-8"), end="")
    print(args.out.name)
    print(args.out.parent.name)
    # Path 作值：赋值 + 间接调用、容器存储 + Path 族排序比较。
    ctor = Path
    q = ctor("/tmp/./r22_probe/x.txt")
    print(q)
    names = [args.out, q, ctor("/tmp/b.txt")]
    names.sort()
    for p in names:
        print(p.name)
    # 关键字绑定的错误路径：未知关键字 → TypeError（CPython 同口径）。
    try:
        args.out.write_text("x", bogus=1)
        print("no error")
    except TypeError:
        print("bad kw")
    shutil.rmtree(base)
    return 0


main()

# --- expect ---
# hello
# c.txt
# b
# /tmp/r22_probe/x.txt
# b.txt
# x.txt
# c.txt
# bad kw
