# argparse BooleanOptionalAction, registration-time argument validation, tuple metavar,
# RawTextHelpFormatter/RawDescriptionHelpFormatter layout.
# Byte-for-byte with CPython 3.11 output.
import argparse
import subprocess
import sys


def child(kind: str, argv: list[str]) -> None:
    if kind == "boa-explicit":
        p = argparse.ArgumentParser(prog="b")
        p.add_argument("--cache", action=argparse.BooleanOptionalAction)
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

# 1. BooleanOptionalAction: regular --xxx, --no-xxx naming, short-option mixing, defaults, prefix abbreviation
b1 = argparse.ArgumentParser(prog="b")
a1 = b1.add_argument("--cache", action=argparse.BooleanOptionalAction)
print(a1.option_strings, a1.dest, a1.default, a1.nargs)
for av in [[], ["--cache"], ["--no-cache"], ["--no-c"], ["--ca"]]:
    print("b1", av, b1.parse_args(av).cache)

b2 = argparse.ArgumentParser(prog="b")
a2 = b2.add_argument("--no-cache", action=argparse.BooleanOptionalAction)
print(a2.option_strings, a2.dest, a2.default, a2.nargs)
for av in [[], ["--no-cache"], ["--no-no-cache"]]:
    print("b2", av, b2.parse_args(av).no_cache)
print(b2.format_usage(), end="")
print(b2.format_help(), end="")

b3 = argparse.ArgumentParser(prog="b")
a3 = b3.add_argument("-c", "--no-cache", action=argparse.BooleanOptionalAction)
print(a3.option_strings, a3.dest)
for av in [[], ["-c"], ["--no-cache"]]:
    print("b3", av, b3.parse_args(av).no_cache)
print(b3.format_usage(), end="")

b4 = argparse.ArgumentParser(prog="b")
b4.add_argument("--cache", action=argparse.BooleanOptionalAction, default=True)
print(b4.parse_args([]).cache, b4.parse_args(["--no-cache"]).cache)

run_child("boa-explicit", ["--cache=1"])

# The string action="BooleanOptionalAction" raises ValueError per CPython
try:
    argparse.ArgumentParser(prog="x").add_argument("--x", action="BooleanOptionalAction")
    print("str-boa no error")
except ValueError as e:
    print("str-boa VE", str(e))

# 2. Registration-time validation
try:
    argparse.ArgumentParser(prog="x").add_argument("--x", action=argparse.BooleanOptionalAction, nargs=2)
    print("boa-nargs no error")
except TypeError as e:
    print("boa-nargs TE", str(e))
try:
    argparse.ArgumentParser(prog="x").add_argument("--x", nargs="bogus")
    print("nargs-bogus no error")
except ValueError as e:
    print("nargs-bogus VE", str(e))
try:
    argparse.ArgumentParser(prog="x").add_argument("--x", nargs="2")
    print("nargs-str2 no error")
except ValueError as e:
    print("nargs-str2 VE", str(e))
try:
    argparse.ArgumentParser(prog="x").add_argument("--x", nargs=0)
    print("nargs-0 no error")
except ValueError as e:
    print("nargs-0 VE", str(e))
try:
    argparse.ArgumentParser(prog="x").add_argument("x", dest="y")
    print("pos-dest no error")
except ValueError as e:
    print("pos-dest VE", str(e))
try:
    argparse.ArgumentParser(prog="x").add_argument("x", dest=None)
    print("pos-dest-none no error")
except ValueError as e:
    print("pos-dest-none VE", str(e))
po = argparse.ArgumentParser(prog="x")
ao = po.add_argument("--opt-x", dest=None)
print("opt-dest-none", ao.dest)

# 3. Tuple metavar (combinations matching CPython 3.11)
m1 = argparse.ArgumentParser(prog="m")
m1.add_argument("--pair", nargs=2, metavar=("X", "Y"), help="two values")
print(m1.format_usage(), end="")
print(m1.format_help(), end="")
nm = m1.parse_args(["--pair", "1", "2"])
print(nm.pair)

# Positional tuple metavar: CPython 3.11's format_help itself fails to unpack, so compare usage and parsing
mp1 = argparse.ArgumentParser(prog="m")
mp1.add_argument("coord", nargs=2, metavar=("L", "R"))
print(mp1.format_usage(), end="")
print(mp1.parse_args(["3", "4"]).coord)

m2 = argparse.ArgumentParser(prog="m")
m2.add_argument("--vals", nargs="*", metavar=("V", "VS"))
print(m2.format_usage(), end="")
print(m2.format_help(), end="")

mp2 = argparse.ArgumentParser(prog="m")
mp2.add_argument("pos", nargs="*", metavar=("P", "PS"))
print(mp2.format_usage(), end="")

m3 = argparse.ArgumentParser(prog="m")
m3.add_argument("--more", nargs="+", metavar=("F", "R"))
m3.add_argument("--opt", nargs="?", metavar=("ONE",))
print(m3.format_usage(), end="")
print(m3.format_help(), end="")

mp3 = argparse.ArgumentParser(prog="m")
mp3.add_argument("q", nargs="?", metavar=("Q",))
print(mp3.format_usage(), end="")

try:
    argparse.ArgumentParser(prog="m").add_argument("--pair", metavar=("X", "Y"))
    print("mv-none-2 NO ERR")
except ValueError as e:
    print("mv-none-2 VE", str(e))
try:
    argparse.ArgumentParser(prog="m").add_argument("--pair", nargs=2, metavar=("X",))
    print("mv-2-1 NO ERR")
except ValueError as e:
    print("mv-2-1 VE", str(e))
try:
    argparse.ArgumentParser(prog="m").add_argument("--pair", nargs="+", metavar=("X",))
    print("mv-plus-1 NO ERR")
except ValueError as e:
    print("mv-plus-1 VE", str(e))
try:
    argparse.ArgumentParser(prog="m").add_argument("pair", nargs=2, metavar=("X", "Y", "Z"))
    print("mv-pos-2-3 NO ERR")
except ValueError as e:
    print("mv-pos-2-3 VE", str(e))

# Tuple metavar nargs error names still use the option/positional display name
mt = argparse.ArgumentParser(prog="m", exit_on_error=False)
mt.add_argument("--pair", nargs=2, metavar=("X", "Y"))
try:
    mt.parse_args(["--pair", "1"])
except argparse.ArgumentError as e:
    print("mv-err", str(e))

# 4. RawTextHelpFormatter keeps description/epilog/help newlines and indentation;
# RawDescriptionHelpFormatter keeps only description newlines, help still wraps
rt = argparse.ArgumentParser(prog="r", formatter_class=argparse.RawTextHelpFormatter,
                             description="desc line1\n  desc line2\n\ndesc line4",
                             epilog="epi1\n  epi2")
rt.add_argument("--foo", metavar="FOO", help="help line1\n  help line2\nhelp line4")
rt.add_argument("bar", help="bar1\nbar2")
print(rt.format_help(), end="")

rd = argparse.ArgumentParser(prog="d", formatter_class=argparse.RawDescriptionHelpFormatter,
                             description="l1\nl2")
rd.add_argument("--x", help="h1\nh2")
print(rd.format_help(), end="")

# --- expect ---
# ['--cache', '--no-cache'] cache None 0
# b1 [] None
# b1 ['--cache'] True
# b1 ['--no-cache'] False
# b1 ['--no-c'] False
# b1 ['--ca'] True
# ['--no-cache', '--no-no-cache'] no_cache None 0
# b2 [] None
# b2 ['--no-cache'] False
# b2 ['--no-no-cache'] False
# usage: b [-h] [--no-cache | --no-no-cache]
# usage: b [-h] [--no-cache | --no-no-cache]
#
# options:
#   -h, --help            show this help message and exit
#   --no-cache, --no-no-cache
# ['-c', '--no-cache', '--no-no-cache'] no_cache
# b3 [] None
# b3 ['-c'] True
# b3 ['--no-cache'] False
# usage: b [-h] [-c | --no-cache | --no-no-cache]
# True False
# == child boa-explicit --cache=1 rc=2
# usage: b [-h] [--cache | --no-cache]
# b: error: argument --cache/--no-cache: ignored explicit argument '1'
# str-boa VE unknown action "BooleanOptionalAction"
# boa-nargs TE BooleanOptionalAction.__init__() got an unexpected keyword argument 'nargs'
# nargs-bogus VE invalid nargs value
# nargs-str2 VE invalid nargs value
# nargs-0 VE nargs for store actions must be != 0; if you have nothing to store, actions such as store true or store const may be more appropriate
# pos-dest VE dest supplied twice for positional argument
# pos-dest-none VE dest supplied twice for positional argument
# opt-dest-none opt_x
# usage: m [-h] [--pair X Y]
# usage: m [-h] [--pair X Y]
#
# options:
#   -h, --help  show this help message and exit
#   --pair X Y  two values
# ['1', '2']
# usage: m [-h] L R
# ['3', '4']
# usage: m [-h] [--vals [V [VS ...]]]
# usage: m [-h] [--vals [V [VS ...]]]
#
# options:
#   -h, --help           show this help message and exit
#   --vals [V [VS ...]]
# usage: m [-h] [P [PS ...]]
# usage: m [-h] [--more F [R ...]] [--opt [ONE]]
# usage: m [-h] [--more F [R ...]] [--opt [ONE]]
#
# options:
#   -h, --help        show this help message and exit
#   --more F [R ...]
#   --opt [ONE]
# usage: m [-h] [Q]
# mv-none-2 VE length of metavar tuple does not match nargs
# mv-2-1 VE length of metavar tuple does not match nargs
# mv-plus-1 VE length of metavar tuple does not match nargs
# mv-pos-2-3 VE length of metavar tuple does not match nargs
# mv-err argument --pair: expected 2 arguments
# usage: r [-h] [--foo FOO] bar
#
# desc line1
#   desc line2
#
# desc line4
#
# positional arguments:
#   bar         bar1
#               bar2
#
# options:
#   -h, --help  show this help message and exit
#   --foo FOO   help line1
#                 help line2
#               help line4
#
# epi1
#   epi2
# usage: d [-h] [--x X]
#
# l1
# l2
#
# options:
#   -h, --help  show this help message and exit
#   --x X       h1 h2
