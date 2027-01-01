# pyadamas: posix-only
# POSIX child closes inherited fds > 2; bare names resolve via PATH; embedded NUL rejects.
import os
import subprocess
import sys
import tempfile

_py = sys.executable if sys.argv[0].endswith(".py") else "python3"
path = tempfile.gettempdir() + "/pyadamas_closefds_" + str(os.getpid())
try:
    os.remove(path)
except OSError:
    pass
f = open(path, "w")
f.write("marker\n")
f.close()
fd = os.open(path, os.O_RDONLY)
print("fd_gt_2", fd > 2)

child = (
    "import os, sys\n"
    "target = sys.argv[1]\n"
    "d = '/proc/self/fd' if os.path.isdir('/proc/self/fd') else '/dev/fd'\n"
    "found = False\n"
    "for name in os.listdir(d):\n"
    "    try:\n"
    "        if os.readlink(d + '/' + name) == target:\n"
    "            found = True\n"
    "    except OSError:\n"
    "        pass\n"
    "print('inherited' if found else 'closed')\n"
)
r = subprocess.run([_py, "-c", child, path], capture_output=True, text=True)
print("run", r.stdout.strip())
p = subprocess.Popen([_py, "-c", child, path], stdout=subprocess.PIPE, text=True)
out, _ = p.communicate()
print("popen", out.strip())

os.close(fd)
os.remove(path)

r2 = subprocess.run(["sh", "-c", "echo path_ok"], capture_output=True, text=True)
print("path", r2.returncode, r2.stdout.strip())
try:
    subprocess.run(["echo", "a" + chr(0) + "b"], capture_output=True)
    print("nul ok")
except ValueError:
    print("nul ValueError")

# Bare program name missing from PATH must raise FileNotFoundError, not run a
# cwd-relative file of the same name.
troot = tempfile.mkdtemp()
marker = troot + "/ran.txt"
prog_name = "pa_nopath_prog_" + str(os.getpid())
prog_path = troot + "/" + prog_name
pf = open(prog_path, "w")
pf.write("#!/bin/sh\necho ran > " + marker + "\n")
pf.close()
os.chmod(prog_path, 0o755)
notfound = False
try:
    subprocess.run([prog_name], cwd=troot, capture_output=True)
except FileNotFoundError:
    notfound = True
except OSError:
    notfound = False
print("nopath", notfound, os.path.exists(marker))

# --- expect ---
# fd_gt_2 True
# run closed
# popen closed
# path 0 path_ok
# nul ValueError
# nopath True False
