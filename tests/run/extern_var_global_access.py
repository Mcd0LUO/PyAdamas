# pyadamas: posix-only
# extern variables: read C global int and FILE*, passing them straight to C functions.
cimport clib as c
cimport cstdio as s

print(c.optind)

f = s.stdout
if f is None:
    print("no stdout")
else:
    s.fputs("hello from C stdout\n", f)

# Writing a C global: reading back immediately sees the new value.
c.optind = 7
print(c.optind)

# --- expect ---
# 1
# hello from C stdout
# 7
