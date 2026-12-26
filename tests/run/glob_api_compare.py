# glob common API comparison (only empty dir and escape, avoiding filesystem state).
import glob
print("empty", glob.glob("/tmp/sb7_no_such_dir_xyz/*"))
print("esc1", glob.escape("a[b]c"))
print("esc2", glob.escape("plain"))

# --- expect ---
# empty []
# esc1 a[[]b]c
# esc2 plain
