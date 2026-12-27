# stdlib/sigs/os.pysig migration regression: module-level functions + scalar constants
# compared with a same-shape CPython 3.14 script; PA-specific semantics (getenv default) recorded as-is.
import os
import os.path as osp
import shutil
import sys
import tempfile

print("consts", os.F_OK, os.X_OK, os.W_OK, os.R_OK)
print("sep", os.sep == ("\\" if sys.platform == "win32" else "/"))
print("linesep", os.linesep == ("\r\n" if sys.platform == "win32" else "\n"))
print("getcwd", isinstance(os.getcwd(), str))
print("getpid", os.getpid() > 0)
print("cpu_count", os.cpu_count() > 0)
print("getenv", os.getenv("PATH") != "")
print("getenv_missing_is_none", os.getenv("__SB5_NO_SUCH_VAR__") is None)
print("getenv_default_empty", os.getenv("__SB5_NO_SUCH_VAR__", "") == "")

# Filesystem operations (temp dir; compare existence rather than path strings)
d = osp.join(tempfile.gettempdir(), "sb5_os_pysig_528test")
shutil.rmtree(d, ignore_errors=True)
os.mkdir(d)
print("mkdir", osp.isdir(d))
os.makedirs(d + "/a/b")
print("makedirs", osp.isdir(d + "/a/b"))
f = d + "/t.txt"
w = open(f, "w")
w.write("hi")
w.close()
print("listdir", sorted(os.listdir(d)))
print("access", os.access(f, os.F_OK), os.access(f, os.R_OK))
os.rename(f, d + "/t2.txt")
print("rename", osp.exists(d + "/t2.txt"), not osp.exists(f))
os.remove(d + "/t2.txt")
print("remove", not osp.exists(d + "/t2.txt"))
shutil.rmtree(d)
print("cleanup", not osp.exists(d))

# from import
from os import getpid, F_OK
print("from_import", getpid() == os.getpid(), F_OK == os.F_OK)

# --- expect ---
# consts 0 1 2 4
# sep True
# linesep True
# getcwd True
# getpid True
# cpu_count True
# getenv True
# getenv_missing_is_none True
# getenv_default_empty True
# mkdir True
# makedirs True
# listdir ['a', 't.txt']
# access True True
# rename True True
# remove True
# cleanup True
# from_import True True
