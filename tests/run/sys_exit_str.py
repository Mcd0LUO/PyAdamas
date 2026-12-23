# sys.exit(str)：CPython 语义 = 把 str 打到 stderr（带换行）后 exit(1)。
# 同时钉住 sys.exit 的 noreturn 流语义：`if not m: sys.exit(...)` 之后的 m
# 一定非 None（re.search 的 Optional[Match] 窄化）。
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
