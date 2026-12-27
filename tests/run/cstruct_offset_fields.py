# C structs in .cpya: ptr[Struct] reads and writes fields at compile-time offsets.
import sys
cimport clib as c

p = c.malloc(8)
c.memset(p, 0, 8)
tm = c.gmtime(p)

print(tm.tm_year)
print(tm.tm_mon)
print(tm.tm_mday)
print(tm.tm_sec)

# 4-byte signed field write-back
tm.tm_year = -5
print(tm.tm_year)
tm.tm_year = 70
print(tm.tm_year)

# Nested pointer field (tm_zone: char*) is Optional[int], nullable.
# Windows UCRT/MSVCRT struct tm has no tm_zone field (36 bytes), reading it directly overflows;
# Win32 uses a separate 64-byte block to verify null/non-null checks; the Linux path stays as-is.
if sys.platform == "win32":
    ztm = c.malloc_tm(64)
    c.memset(ztm, 0, 64)
    if ztm.tm_zone is None:
        c.memset(ztm, 1, 64)
        if ztm.tm_zone is not None:
            print("zone")
    c.free(ztm)
else:
    if tm.tm_zone is None:
        print("no zone")
    else:
        print("zone")

c.free(p)

# --- expect ---
# 70
# 0
# 1
# 0
# -5
# 70
# zone
