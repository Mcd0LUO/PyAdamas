p = "/tmp/pyadamas_fio_reraise.txt"
prop = 0
try:
    with open(p, "w") as f:
        f.write("bad")
        raise ValueError("x")
except ValueError:
    prop = 1
print("with_exc", prop)
import os
os.remove(p)
print("cleanup", 1)

# --- expect ---
# with_exc 1
# cleanup 1
