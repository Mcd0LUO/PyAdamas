# expect: unsupported: attribute assignment base time.struct_time
# time.struct_time is read-only: attribute and item assignment must be rejected at compile time.
import time

t = time.localtime(0)
t.tm_year = 1
t[0] = 1
