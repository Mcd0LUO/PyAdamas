# R47 B04：os.uname() 的 5 个 str 字段（posix.uname_result）。
import os

u = os.uname()
print(u.sysname)
print(u.machine != "")
print(u.nodename != "", u.release != "", u.version != "")
