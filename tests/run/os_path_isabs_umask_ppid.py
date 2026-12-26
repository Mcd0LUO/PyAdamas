# os.path.isabs / commonprefix, os.umask restore, os.altsep platform value, Win64/POSIX getppid real value.
import os
import subprocess
import sys

if "--ppid-child" in sys.argv:
    print(os.getppid() == int(sys.argv[-1]))
else:
    if sys.platform == "win32":
        print("isabs_ok", os.path.isabs("C:\\x") and os.path.isabs("C:/x") and os.path.isabs("C:/")
              and os.path.isabs("\\\\srv\\sh") and os.path.isabs("//srv/sh")
              and not os.path.isabs("\\x") and not os.path.isabs("/") and not os.path.isabs("\\")
              and not os.path.isabs("x\\y") and not os.path.isabs("C:x") and not os.path.isabs(""))
    else:
        print("isabs_ok", os.path.isabs("/") and os.path.isabs("/a/b") and not os.path.isabs("a/b")
              and not os.path.isabs("\\x") and not os.path.isabs(""))

    print("commonprefix", os.path.commonprefix(["abc", "abd"]),
          os.path.commonprefix(["中文测试", "中文测度"]),
          os.path.commonprefix(["中文测试", "中文测量", "中文"]),
          os.path.commonprefix(["🙂a", "🙂b"]),
          os.path.commonprefix(["🙂一", "🙂二"]),
          os.path.commonprefix(["only"]),
          os.path.commonprefix(["flower", "flow", "flight"]))
    empt: list[str] = []
    print("commonprefix_empty", repr(os.path.commonprefix(empt)), repr(os.path.commonprefix(["", "abc"])))
    prefix_s = os.path.commonprefix(["abcdef", "abcxyz"])
    print("commonprefix_len", len(prefix_s), prefix_s == "abc")

    mask0 = 0o400 if sys.platform == "win32" else 0o077
    old = os.umask(mask0)
    try:
        cur_back = os.umask(old)
        print("umask_roundtrip", cur_back == mask0)
    finally:
        os.umask(old)
    print("umask_restored", os.umask(old) == old)

    print("altsep_ok", os.altsep == "/" if sys.platform == "win32" else os.altsep is None)

    cmd = []
    if sys.argv[0].endswith(".py"):
        cmd = [sys.executable, sys.argv[0], "--ppid-child", str(os.getpid())]
    else:
        cmd = [sys.argv[0], "--ppid-child", str(os.getpid())]
    r = subprocess.run(cmd, capture_output=True, text=True)
    print("ppid_self_child", r.returncode == 0 and r.stdout.strip() == "True")
    print("ppid_pos", os.getppid() > 0)
# --- expect ---
# isabs_ok True
# commonprefix ab 中文测 中文 🙂 🙂 only fl
# commonprefix_empty '' ''
# commonprefix_len 3 True
# umask_roundtrip True
# umask_restored True
# altsep_ok True
# ppid_self_child True
# ppid_pos True
