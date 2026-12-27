# time.struct_time (0.518 C part): localtime/gmtime/strptime return objects with tm_* attributes,
# while keeping the old tuple semantics (len / index / slice / strftime argument). Byte-identical with CPython 3.14.4.
import time

t = time.localtime(0)
print(t.tm_year, t.tm_mon, t.tm_mday, t.tm_hour, t.tm_min, t.tm_sec)
print(len(t))
print(t[0], t[-1])
print(t[:6])
print(t[:6] == (1970, 1, 1, 0, 0, 0))
g = time.gmtime(0)
print(g.tm_year, g.tm_mon, g.tm_mday)
print(time.strftime('%Y-%m-%d', t))
s = time.strptime('2020-01-01', '%Y-%m-%d')
print(s.tm_year, s.tm_mon, s.tm_mday)
print(len(s))

# --- expect ---
# 1970 1 1 8 0 0
# 9
# 1970 0
# (1970, 1, 1, 8, 0, 0)
# False
# 1970 1 1
# 1970-01-01
# 2020 1 1
# 9
