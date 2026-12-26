"""Path as value + native attributes/positional/keyword methods on dynamic receiver.

Dynamic receiver means an expression with static type unknown (argparse type=Path result):
  * attribute .parent/.name uses runtime native attr table (Path branch of pa_dyn_get_attr);
  * positional method .is_file() uses native positional method table (Path branch of pa_dyn_resolve_site);
  * keyword method .mkdir(parents=...)/.write_text(encoding=...)/.read_text(encoding=...)
    uses runtime keyword binding (pa_dyn_call_kw).
Path as value: type=Path passed to argparse, assigned to var then indirect call, container storage and sorting;
Path family sorting follows CPython PurePath rules (_parts tuple lexicographic order, not whole-string compare).

Boundaries (not in this case): dynamic keyword calls on user class instances are rejected in pyadamas
with clear TypeError (runtime name table has no param names; CPython calls normally); only native
kinds like Path support keyword binding.
"""
import shutil
import tempfile
from argparse import ArgumentParser
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    # Case has hardcoded /tmp/./r22_probe/... reference paths (sort expectation depends on same /tmp prefix);
    # explicit dir="/tmp" avoids external TMPDIR (e.g. CI/nightly build/tmp) changing sort expectation.
    base = tempfile.mkdtemp(prefix="r22_probe_", dir="/tmp")
    ap = ArgumentParser(prog="r22probe")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv if argv is not None else ["--out", base + "/a/b/c.txt"])
    # dynamic receiver: args.out static type unknown, runtime is Path.
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text("hello\n", encoding="utf-8")
    print(args.out.read_text(encoding="utf-8"), end="")
    print(args.out.name)
    print(args.out.parent.name)
    # Path as value: assignment + indirect call, container storage + Path family sort comparison.
    ctor = Path
    q = ctor("/tmp/./r22_probe/x.txt")
    print(q)
    names = [args.out, q, ctor("/tmp/b.txt")]
    names.sort()
    for p in names:
        print(p.name)
    # keyword binding error path: unknown keyword -> TypeError (same as CPython).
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
