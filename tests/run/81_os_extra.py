# os / os.path 补充：makedirs / getpid / chdir / chmod / access /
# realpath / getsize / getmtime / split / samefile，以及 sep / linesep / F_OK 常量。
# 直接使用 os.path.xxx 属性访问（import os 后可用）；临时目录用 mkdtemp 独立隔离，
# 避免 O0/O2 并发验收时共享固定系统临时目录互相清理撞车。
import os
import shutil
import sys
import tempfile
from os import sep, linesep, F_OK, R_OK

tmp = tempfile.gettempdir()
print(sep == ("\\" if sys.platform == "win32" else "/"), linesep == ("\r\n" if sys.platform == "win32" else "\n"))
print(os.getpid() > 0)
print(os.access(tmp, F_OK))

root = tempfile.mkdtemp(prefix="pa_os_extra_")
d = os.path.join(root, "a")
try:
    os.makedirs(d, True)
    print(os.path.isdir(d))
    os.makedirs(d, True)
    print(os.path.exists(d))

    f = os.path.join(d, "a.txt")
    h = open(f, "w")
    h.write("hello")
    h.close()

    print(os.path.getsize(f))
    print(os.path.getmtime(f) > 0)
    parts = os.path.split(f)
    print(parts[0].replace("\\", "/") == d.replace("\\", "/"), parts[1])
    print(os.path.realpath(f).replace("\\", "/") == os.path.realpath(d).replace("\\", "/") + "/a.txt")
    print(os.path.samefile(f, f))
    print(os.path.samefile(f, d))

    os.chmod(f, 0o644)
    print(os.access(f, R_OK))

    old = os.getcwd()
    os.chdir(d)
    try:
        print(os.getcwd().replace("\\", "/") == os.path.realpath(d).replace("\\", "/"))
    finally:
        os.chdir(old)

    os.remove(f)
    os.rmdir(d)
    print(os.path.exists(d))
finally:
    shutil.rmtree(root, ignore_errors=True)
# --- expect ---
# True True
# True
# True
# True
# True
# 5
# True
# True a.txt
# True
# True
# False
# True
# True
# False
