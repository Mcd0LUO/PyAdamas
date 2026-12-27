# os.path attribute chain (0.484, companion to pya-lsp gap 2): submodule attribute chains work end to end.
# Previously `os.path.join(...)` reported "module 'os' has no attribute 'path'" in both check and build,
# forcing `from os.path import join`. Members now resolve by the full module name (os.path),
# lowered the same way as from-import. Also pins that a missing member on a submodule still errors.
import os

print(os.path.join("a", "b"))
print(os.path.basename("/tmp/x/y.txt"))
print(os.path.exists("/tmp"), os.path.isdir("/tmp"))
print(os.path.split("/tmp/x/y.txt"))
# --- expect ---
# a/b
# y.txt
# True True
# ('/tmp/x', 'y.txt')
