# argparse long tail: prefix_chars / fromfile_prefix_chars / conflict_handler=resolve.
import argparse
import shutil
import tempfile


def run_prefix():
    p = argparse.ArgumentParser(prog="p", prefix_chars="+", add_help=False)
    p.add_argument("+v", action="store_true")
    p.add_argument("++name", default="none")
    p.add_argument("+n", type=int)
    p.add_argument("+verbose", action="store_true")
    p.add_argument("+a", action="store_true")
    p.add_argument("+b", action="store_true")
    a = p.parse_args(["+v", "++name", "bob", "+n", "3", "+verbose"])
    print("prefix", a.v, a.name, a.n, a.verbose)
    b = p.parse_args(["+ab", "+n=7"])
    print("prefix_bundle", b.a, b.b, b.n, b.name)
    m = argparse.ArgumentParser(prog="m", prefix_chars="+-", add_help=False)
    m.add_argument("-v", action="store_true")
    m.add_argument("+q", action="store_true")
    r = m.parse_args(["-v", "+q"])
    print("multi_prefix", r.v, r.q)


def run_fromfile():
    d = tempfile.mkdtemp(prefix="pya_argfile_")
    try:
        p = argparse.ArgumentParser(prog="p", fromfile_prefix_chars="@")
        p.add_argument("--name")
        p.add_argument("--count", type=int)
        p.add_argument("files", nargs="*")
        f1 = d + "/a.args"
        h = open(f1, "w")
        h.write("--name\nalice\n--count\n2\nfile1.txt\n")
        h.close()
        a = p.parse_args(["@" + f1, "file2.txt"])
        print("fromfile", a.name, a.count, a.files)
        f2 = d + "/b.args"
        h = open(f2, "w")
        h.write("@" + f1 + "\nfile3.txt\n")
        h.close()
        b = p.parse_args(["@" + f2])
        print("nested", b.name, b.count, b.files)
        p2 = argparse.ArgumentParser(prog="p", fromfile_prefix_chars="@",
                                     exit_on_error=False)
        p2.add_argument("--name")
        try:
            p2.parse_known_args(["@" + d + "/missing.args"])
            print("bad_missing")
        except argparse.ArgumentError:
            print("missing_argument_error")
    finally:
        shutil.rmtree(d, ignore_errors=True)


def run_resolve():
    p = argparse.ArgumentParser(prog="p", conflict_handler="resolve", add_help=False)
    p.add_argument("-f", "--foo", action="store_true")
    p.add_argument("-b", action="store_true")
    p.add_argument("-f", "--frob", action="store_true")
    a = p.parse_args(["-f"])
    print("resolve_f", a.frob, a.foo, a.b)
    c = p.parse_args(["--foo"])
    print("resolve_old", c.foo, c.frob, c.b)
    q = argparse.ArgumentParser(prog="q", conflict_handler="resolve", add_help=False)
    q.add_argument("--x", action="store_true")
    q.add_argument("-y", action="store_true")
    q.add_argument("--x", action="store_true")
    d = q.parse_args(["--x"])
    print("resolve_replace", d.x, d.y)
    try:
        argparse.ArgumentParser(prog="z", conflict_handler="bogus")
        print("bad_conflict_handler")
    except ValueError:
        print("conflict_handler_value_error")


run_prefix()
run_fromfile()
run_resolve()
# --- expect ---
# prefix True bob 3 True
# prefix_bundle True True 7 none
# multi_prefix True True
# fromfile alice 2 ['file1.txt', 'file2.txt']
# nested alice 2 ['file1.txt', 'file3.txt']
# missing_argument_error
# resolve_f True False False
# resolve_old True False False
# resolve_replace True False
# conflict_handler_value_error
