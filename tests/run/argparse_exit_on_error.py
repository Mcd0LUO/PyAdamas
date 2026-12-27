# argparse exit_on_error=False ArgumentError boundary, multi-option / joined display,
# and --long=1 ambiguity errors. Byte-for-byte with CPython 3.11 output (3.14 changed the missing-required exit code for exit_on_error=False).
import argparse
import subprocess
import sys


def child(kind: str, argv: list[str]) -> None:
    if kind == "req":
        p = argparse.ArgumentParser(prog="e", exit_on_error=False)
        p.add_argument("--req", required=True)
        p.add_argument("pos")
        p.parse_args(argv)
    elif kind == "reqmutex":
        p = argparse.ArgumentParser(prog="e", exit_on_error=False)
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--foo")
        g.add_argument("--bar")
        p.parse_args(argv)
    elif kind == "unknown":
        p = argparse.ArgumentParser(prog="e", exit_on_error=False)
        p.add_argument("--known")
        p.parse_args(argv)
    elif kind == "ambig":
        p = argparse.ArgumentParser(prog="e", exit_on_error=False)
        p.add_argument("--long-name")
        p.add_argument("--long-other")
        p.parse_args(argv)
    elif kind == "ambig-true":
        p = argparse.ArgumentParser(prog="e", exit_on_error=True)
        p.add_argument("--long-name")
        p.add_argument("--long-other")
        p.parse_args(argv)
    elif kind == "multi-int":
        p = argparse.ArgumentParser(prog="tool")
        p.add_argument("-n", "--num", type=int)
        p.parse_args(argv)
    elif kind == "pos-mv":
        p = argparse.ArgumentParser(prog="tool")
        p.add_argument("pos", type=int, metavar="POSMV")
        p.parse_args(argv)
    print("child-unexpected-ok")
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

# 1. exit_on_error=False: argument-level errors raise ArgumentError, caught in-process, and str(e) matches CPython
p1 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p1.add_argument("-n", "--num", type=int)
p1.add_argument("--only", type=int)
for av in [["-n", "bad"], ["--num", "bad"]]:
    try:
        p1.parse_args(av)
        print("NO ERR", av)
    except argparse.ArgumentError as e:
        print("AE", str(e))
try:
    p1.parse_args(["--only", "bad"])
except argparse.ArgumentError as e:
    print("AE", str(e))

p2 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p2.add_argument("-c", "--choice", choices=["a", "b"])
try:
    p2.parse_args(["--choice", "z"])
except argparse.ArgumentError as e:
    print("AE-choice", str(e))

p3 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p3.add_argument("-f", "--foo")
p3.add_argument("-n", "--num", type=int, nargs=2)
p3.add_argument("--plus", nargs="+")
for av in [["-f"], ["--foo"], ["-n", "1"], ["--plus"]]:
    try:
        p3.parse_args(av)
        print("NO ERR", av)
    except argparse.ArgumentError as e:
        print("AE", str(e))

p4 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p4.add_argument("-v", "--verbose", action="store_true")
try:
    p4.parse_args(["--verbose=1"])
except argparse.ArgumentError as e:
    print("AE", str(e))

p5 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p5.add_argument("val", type=int)
try:
    p5.parse_args(["bad"])
except argparse.ArgumentError as e:
    print("AE", str(e))

p6 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p6.add_argument("pos", type=int, metavar="POSMV")
try:
    p6.parse_args(["bad"])
except argparse.ArgumentError as e:
    print("AE", str(e))

p7 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p7.add_argument("-d", "--default", type=int, default="oops")
try:
    p7.parse_args([])
except argparse.ArgumentError as e:
    print("AE", str(e))

p8 = argparse.ArgumentParser(prog="e", exit_on_error=False)
g8 = p8.add_mutually_exclusive_group()
g8.add_argument("-a", "--aa")
g8.add_argument("--bb")
try:
    p8.parse_args(["--aa", "1", "--bb", "2"])
except argparse.ArgumentError as e:
    print("AE", str(e))

p9 = argparse.ArgumentParser(prog="e", exit_on_error=False)
p9.add_argument("-f", "--file", type=argparse.FileType("r"))
try:
    p9.parse_args(["-f", "no_such_eoe_file_24680.txt"])
except argparse.ArgumentError as e:
    print("AE", str(e))

# BOA explicit extra-argument error under exit_on_error=False
pb = argparse.ArgumentParser(prog="b", exit_on_error=False)
pb.add_argument("--cache", action=argparse.BooleanOptionalAction)
try:
    pb.parse_args(["--cache=1"])
except argparse.ArgumentError as e:
    print("AE-boa", str(e))

# parse_known_args under exit_on_error=False also raises ArgumentError; unknown arguments still return as extras
pk = argparse.ArgumentParser(prog="e", exit_on_error=False)
pk.add_argument("--n", type=int)
try:
    pk.parse_known_args(["--n", "bad"])
except argparse.ArgumentError as e:
    print("AE-pk", str(e))
ns_k, ex_k = pk.parse_known_args(["--zzz"])
print("pk-extras", ex_k)

# 2. Cases where exit_on_error=False still goes through self.error (exit code 2): required, required mutually exclusive groups,
# unrecognized arguments, ambiguous options (same as CPython)
run_child("req", [])
run_child("reqmutex", [])
run_child("unknown", ["--zzz"])
run_child("ambig", ["--long=1"])
run_child("ambig", ["--long"])
run_child("ambig-true", ["--long=1"])
run_child("multi-int", ["-n", "xx"])
run_child("multi-int", ["--num", "yy"])
run_child("pos-mv", ["bad"])

# --- expect ---
# AE argument -n/--num: invalid int value: 'bad'
# AE argument -n/--num: invalid int value: 'bad'
# AE argument --only: invalid int value: 'bad'
# AE-choice argument -c/--choice: invalid choice: 'z' (choose from 'a', 'b')
# AE argument -f/--foo: expected one argument
# AE argument -f/--foo: expected one argument
# AE argument -n/--num: expected 2 arguments
# AE argument --plus: expected at least one argument
# AE argument -v/--verbose: ignored explicit argument '1'
# AE argument val: invalid int value: 'bad'
# AE argument POSMV: invalid int value: 'bad'
# AE argument -d/--default: invalid int value: 'oops'
# AE argument --bb: not allowed with argument -a/--aa
# AE argument -f/--file: can't open 'no_such_eoe_file_24680.txt': [Errno 2] No such file or directory: 'no_such_eoe_file_24680.txt'
# AE-boa argument --cache/--no-cache: ignored explicit argument '1'
# AE-pk argument --n: invalid int value: 'bad'
# pk-extras ['--zzz']
# == child req  rc=2
# usage: e [-h] --req REQ pos
# e: error: the following arguments are required: --req, pos
# == child reqmutex  rc=2
# usage: e [-h] (--foo FOO | --bar BAR)
# e: error: one of the arguments --foo --bar is required
# == child unknown --zzz rc=2
# usage: e [-h] [--known KNOWN]
# e: error: unrecognized arguments: --zzz
# == child ambig --long=1 rc=2
# usage: e [-h] [--long-name LONG_NAME] [--long-other LONG_OTHER]
# e: error: ambiguous option: --long=1 could match --long-name, --long-other
# == child ambig --long rc=2
# usage: e [-h] [--long-name LONG_NAME] [--long-other LONG_OTHER]
# e: error: ambiguous option: --long could match --long-name, --long-other
# == child ambig-true --long=1 rc=2
# usage: e [-h] [--long-name LONG_NAME] [--long-other LONG_OTHER]
# e: error: ambiguous option: --long=1 could match --long-name, --long-other
# == child multi-int -n xx rc=2
# usage: tool [-h] [-n NUM]
# tool: error: argument -n/--num: invalid int value: 'xx'
# == child multi-int --num yy rc=2
# usage: tool [-h] [-n NUM]
# tool: error: argument -n/--num: invalid int value: 'yy'
# == child pos-mv bad rc=2
# usage: tool [-h] POSMV
# tool: error: argument POSMV: invalid int value: 'bad'
