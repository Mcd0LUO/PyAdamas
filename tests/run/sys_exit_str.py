# sys.exit(str): CPython semantics = print str to stderr (with newline) then exit(1).
# Also pins sys.exit noreturn flow semantics: after `if not m: sys.exit(...)`, m
# is definitely not None (re.search Optional[Match] narrowing).
import re
import subprocess
import sys


def child() -> None:
    def find(text: str) -> int:
        m = re.search(r"b+", text)
        if not m:
            sys.exit("no match in " + text)
        return m.start()

    print("found", find("aabbb"))
    sys.exit("fatal: boom")


def run() -> None:
    cmd: list[str] = []
    if sys.argv[0].endswith(".py"):
        cmd.append(sys.executable)
    cmd.append(sys.argv[0])
    cmd.append("--child")
    r = subprocess.run(cmd, capture_output=True, text=True)
    print("rc", r.returncode)
    print("stdout", repr(r.stdout))
    print("stderr", repr(r.stderr))


if len(sys.argv) > 1 and sys.argv[1] == "--child":
    child()
else:
    run()
# --- expect ---
# rc 1
# stdout 'found 2\n'
# stderr 'fatal: boom\n'
