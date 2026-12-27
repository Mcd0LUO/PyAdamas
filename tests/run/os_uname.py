# pyadamas: posix-only
# os.uname (0.520): 5 string attributes. Byte-identical with CPython 3.14.4.
# sysname/machine are host values; both sides read the same uname(2), so printing directly compares.
import os

u = os.uname()
print(u.sysname)
print(u.machine)
print(u.nodename != '')
print(u.release != '')
print(u.version != '')

# --- expect ---
# Linux
# x86_64
# True
# True
# True
