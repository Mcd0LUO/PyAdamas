# argparse negative-float recognition, FileType and callable-class-instance type conversion,
# type callability validation at registration. Byte-for-byte with CPython 3.11 output.
import argparse
import os
import subprocess
import sys
from pathlib import Path


def read_all(obj) -> str:
    # Local variable annotations are not evaluated at CPython runtime (compatible with 3.11 without the file builtin),
    # while letting PyAdamas statically call read/close on file methods.
    f: file = obj
    s = f.read()
    f.close()
    return s


class Prefixer:
    prefix: str

    def __init__(self, prefix: str) -> None:
        self.prefix = prefix

    def __call__(self, s: str) -> str:
        return self.prefix + s


class Doubler:
    def __call__(self, s: str) -> int:
        return int(s) * 2


class CheckedCode:
    def __call__(self, s: str) -> str:
        if s == "bad":
            raise argparse.ArgumentTypeError("custom bad value: " + s)
        return "OK-" + s


def upper_type(s: str) -> str:
    return s.upper()


def child(kind: str, argv: list[str]) -> None:
    if kind == "ft-open":
        p = argparse.ArgumentParser(prog="ftool")
        p.add_argument("-f", "--file", type=argparse.FileType("r"))
        p.parse_args(argv)
        print("unexpected-ok")
    elif kind == "negopt-val":
        p = argparse.ArgumentParser(prog="n")
        p.add_argument("--flt", type=float)
        p.add_argument("-1", action="store_true")
        ns = p.parse_args(argv)
        print(ns.flt)
    elif kind == "neg-trail-dot":
        p = argparse.ArgumentParser(prog="n")
        p.add_argument("--flt", type=float)
        p.parse_args(argv)
        print("unexpected-ok")
    elif kind == "atype-child":
        p = argparse.ArgumentParser(prog="t")
        p.add_argument("--code", type=CheckedCode())
        ns = p.parse_args(argv)
        print(ns.code)
    sys.exit(0)


def run_child(kind: str, argv: list[str]) -> None:
    cmd: list[str] = []
    if sys.argv[0].endswith(".py"):
        cmd.append(sys.executable)
    cmd.append(sys.argv[0])
    cmd.append("--child")
    cmd.append(kind)
    for a in argv:
        cmd.append(a)
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30.0)
    out = r.stdout.replace("\r\n", "\n")
    err = r.stderr.replace("\r\n", "\n")
    print("== child " + kind + " " + " ".join(argv) + " rc=" + str(r.returncode))
    sys.stdout.write(out)
    sys.stdout.write(err)


if len(sys.argv) > 1 and sys.argv[1] == "--child":
    child(sys.argv[2], sys.argv[3:])

# 1. Negative integers and negative floats (including -.5 form) parse by value
p = argparse.ArgumentParser(prog="neg")
p.add_argument("--flt", type=float)
p.add_argument("--num", type=int)
p.add_argument("pos", nargs="?")
print(vars(p.parse_args(["--flt", "-0.5"]))["flt"])
print(vars(p.parse_args(["--flt", "-.5"]))["flt"])
print(vars(p.parse_args(["--flt=-.5"]))["flt"])
print(p.parse_args(["-4.5"]).pos)
print(p.parse_args(["-3"]).pos)
n1 = p.parse_args(["--flt", "-2.5", "-4.5"])
print(n1.flt, n1.pos)
n2 = p.parse_args(["--num", "-3"])
print(n2.num)

# Collect negative floats under nargs
p2 = argparse.ArgumentParser(prog="neg2")
p2.add_argument("--vals", type=float, nargs=2)
p2.add_argument("--many", type=float, nargs="*")
print(p2.parse_args(["--vals", "-1.5", "-.25"]).vals)
print(p2.parse_args(["--many", "-0.5", "-2.5"]).many)

# After registering a negative-number-style option like -1, negative-number tokens are options again
p3 = argparse.ArgumentParser(prog="negopt")
p3.add_argument("-1", action="store_true")
p3.add_argument("--flt", type=float)
ns3 = p3.parse_args(["-1"])
print(getattr(ns3, "1") == True)
run_child("negopt-val", ["--flt", "-1"])
run_child("neg-trail-dot", ["--flt", "-5."])

# 2. FileType opens and reads a file, failures become ArgumentTypeError messages
fname = "argparse_ft_case_input.txt"
w = open(fname, "w")
w.write("file-content-line\n")
w.close()
pf = argparse.ArgumentParser(prog="ft")
pf.add_argument("-f", "--file", type=argparse.FileType("r"))
pf.add_argument("--file2", type=argparse.FileType())
nf = pf.parse_args(["-f", fname, "--file2", fname])
print(read_all(nf.file))
print(read_all(nf.file2).strip())
os.remove(fname)
run_child("ft-open", ["-f", "no_such_argparse_ft_98765.txt"])

# 3. Callable class instances, custom functions, Path types
pc = argparse.ArgumentParser(prog="c")
pc.add_argument("--pre", type=Prefixer("tag:"))
pc.add_argument("--also", type=Prefixer("alt:"))
pc.add_argument("--dbl", type=Doubler())
pc.add_argument("--up", type=upper_type)
pc.add_argument("--p", type=Path)
nc = pc.parse_args(["--pre", "abc", "--also", "xyz", "--dbl", "21",
                    "--up", "hi", "--p", "dir/sub/leaf.txt"])
print(nc.pre, nc.also, nc.dbl, nc.up, nc.p.name)

# ArgumentTypeError under exit_on_error=False converts to ArgumentError; default mode goes error(2)
pe = argparse.ArgumentParser(prog="t", exit_on_error=False)
pe.add_argument("--code", type=CheckedCode())
try:
    pe.parse_args(["--code", "bad"])
    print("no-error")
except argparse.ArgumentError as e:
    print("ATE-AE", str(e))
print(pe.parse_args(["--code", "good"]).code)
run_child("atype-child", ["--code", "bad"])

# 4. Non-callable type values raise ValueError at registration
try:
    argparse.ArgumentParser(prog="r").add_argument("--x", type="xyz")
    print("type-str no error")
except ValueError as e:
    print("type-str VE", str(e))
try:
    argparse.ArgumentParser(prog="r").add_argument("--x", type=123)
    print("type-int no error")
except ValueError as e:
    print("type-num VE", str(e))

# --- expect ---
# -0.5
# -0.5
# -0.5
# -4.5
# -3
# -2.5 -4.5
# -3
# [-1.5, -0.25]
# [-0.5, -2.5]
# True
# == child negopt-val --flt -1 rc=2
# usage: n [-h] [--flt FLT] [-1]
# n: error: argument --flt: expected one argument
# == child neg-trail-dot --flt -5. rc=2
# usage: n [-h] [--flt FLT]
# n: error: argument --flt: expected one argument
# file-content-line
#
# file-content-line
# == child ft-open -f no_such_argparse_ft_98765.txt rc=2
# usage: ftool [-h] [-f FILE]
# ftool: error: argument -f/--file: can't open 'no_such_argparse_ft_98765.txt': [Errno 2] No such file or directory: 'no_such_argparse_ft_98765.txt'
# tag:abc alt:xyz 42 HI leaf.txt
# ATE-AE argument --code: custom bad value: bad
# OK-good
# == child atype-child --code bad rc=2
# usage: t [-h] [--code CODE]
# t: error: argument --code: custom bad value: bad
# type-str VE 'xyz' is not callable
# type-num VE 123 is not callable
