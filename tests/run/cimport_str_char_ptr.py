# cimport string boundaries: passing str to C char* uses the data offset (24); C char* returns scan pub
cimport clib as c

# str passed to C: strlen must get the UTF-8 byte count (6), not the codepoint count (2)
print(c.strlen("中文"))
print(c.strlen("abc"))
print(c.strlen(""))

# Pass a mixed string containing non-ASCII
print(c.strlen("a中b文c"))

# C returns char*: copying into PyAdamasStr scans to compute codepoints
name = c.getenv("PYADAMAS_NOT_SET_XYZ")
print(name is None)

# Pass bytes to C (BufBytes data offset also changed from 16 to 24)
print(len(b"\xe4\xb8\xad"), len_bytes(b"\xe4\xb8\xad"))

# Constant string (C global char*)
print(c.NAME, len(c.NAME))

# --- expect ---
# 6
# 3
# 0
# 9
# True
# 3 3
# pyadamas 8
