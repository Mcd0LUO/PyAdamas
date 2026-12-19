# os / os.path 补充：makedirs / getpid / chdir / chmod / access /
# realpath / getsize / getmtime / split / samefile，以及 sep / linesep / F_OK 常量。
# 注：os.path 要用 from-import（PyAdamas 不支持 os.path.xxx 这种属性链）。
import os
import sys
import tempfile
from os import sep, linesep, F_OK, R_OK
from os.path import isdir, exists, getsize, getmtime, split, realpath, samefile

tmp = tempfile.gettempdir()
print(sep == ("\\" if sys.platform == "win32" else "/"), linesep == ("\r\n" if sys.platform == "win32" else "\n"))
print(os.getpid() > 0)
print(os.access(tmp, F_OK))

d = tmp + "/py23_os_test_dir"
# 幂等清理：上一次跑（或别的用例）失败可能留下这个目录，甚至留下 0o111
# 这种不可写权限。不清理的话 `makedirs(..., True)` 会在已存在时抛
# FileExistsError（CPython 也一样），于是本用例从「测 os 行为」变成
# 「测上一轮的残留」。实测残留目录 `d--------x` 让 CPython 与 PyAdamas 都挂。
if exists(d):
    os.chmod(d, 448)
    leftover = d + "/a.txt"
    if exists(leftover):
        os.remove(leftover)
    os.rmdir(d)
os.makedirs(d, True)
print(isdir(d))
os.makedirs(d, True)
print(exists(d))

f = d + "/a.txt"
h = open(f, "w")
h.write("hello")
h.close()

print(getsize(f))
print(getmtime(f) > 0)
parts = split(f)
print(parts[0].replace("\\", "/") == d.replace("\\", "/"), parts[1])
print(realpath(f).replace("\\", "/") == realpath(d).replace("\\", "/") + "/a.txt")
print(samefile(f, f))
print(samefile(f, d))

os.chmod(f, 420)
print(os.access(f, R_OK))

old = os.getcwd()
os.chdir(d)
print(os.getcwd().replace("\\", "/") == realpath(d).replace("\\", "/"))
os.chdir(old)

os.remove(f)
os.rmdir(d)
print(exists(d))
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
