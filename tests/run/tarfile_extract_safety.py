# Extraction rejects a symlink member that redirects a later file outside the root.
# pyadamas: lang-gaps
import os
import tempfile
from io import BytesIO
import tarfile
from tarfile import TarInfo

root = tempfile.mkdtemp()
outside = tempfile.mkdtemp()
b = BytesIO()
tf = tarfile.open(fileobj=b, mode="w")
sl = TarInfo("evil")
sl.type = tarfile.SYMTYPE
sl.linkname = outside
tf.addfile(sl)
f = TarInfo("evil/payload.txt")
f.size = 3
tf.addfile(f, BytesIO(b"pwn"))
tf.close()
b.seek(0)
caught = False
try:
    with tarfile.open(fileobj=b, mode="r") as rd:
        rd.extractall(root)
except tarfile.TarError:
    caught = True
print(caught, os.path.exists(outside + "/payload.txt"))

# Relative traversal in a link target is rejected before creating the link.
b2 = BytesIO()
tf2 = tarfile.open(fileobj=b2, mode="w")
sl2 = TarInfo("rel")
sl2.type = tarfile.SYMTYPE
sl2.linkname = "../outside.txt"
tf2.addfile(sl2)
tf2.close()
b2.seek(0)
caught2 = False
try:
    with tarfile.open(fileobj=b2, mode="r") as rd2:
        rd2.extractall(root)
except tarfile.TarError:
    caught2 = True
print(caught2, os.path.islink(root + "/rel"))

# --- expect ---
# True False
# True False
