# Structs by value: C returns small structs, PyAdamas constructs structs passed by value, value-semantic copies.
cimport clib as c

# div_t is 8 bytes, INTEGER return in rax
d = c.div(7, 3)
print(d.quot)
print(d.rem)

# C long changes with ABI: ldiv_t is 16 bytes on LP64, 8 bytes on Win64.
l = c.ldiv(-9, 4)
print(l.quot)
print(l.rem)

# in_addr is 4 bytes, passed by value in an integer register; C returns char* copied into str
a = in_addr(c.htonl(3232235777))
print(c.inet_ntoa(a))

# Structs are value types: assignment copies the whole payload
e = d
d.quot = 5
print(e.quot)
print(d.quot)

# --- expect ---
# 2
# 1
# -2
# -1
# 192.168.1.1
# 2
# 5
