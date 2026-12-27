# C varargs: printf(fmt, ...) integer/float/string arguments use integer registers,
# xmm and the data pointer respectively; %al records the number of vector registers used before the call.
cimport clib as c

n = c.printf("x=%d y=%.2f s=%s\n", 3, 1.5, "ok")
print(n)

m = c.printf("%d %.1f %.1f %d\n", 1, 2.5, 3.5, 4)
print(m)

# --- expect ---
# x=3 y=1.50 s=ok
# 16
# 1 2.5 3.5 4
# 12
