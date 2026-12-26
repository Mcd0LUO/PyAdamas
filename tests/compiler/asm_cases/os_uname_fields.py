# os.uname() 5 str fields (posix.uname_result).
import os

u = os.uname()
print(u.sysname)
print(u.machine != "")
print(u.nodename != "", u.release != "", u.version != "")
