# pyadamas: posix-only
# Native/stdlib interface table completion: constant values + newly added runtime functions (output matches CPython 3.14).
#
# These members previously raised module 'X' has no attribute 'Y' in --imports / build mode,
# or returned unknown, disabling type checking at call sites. Constants are fixed to the **target platform** (Linux
# x86-64) and the project's reference CPython 3.14.4; see comments in stdlib/sigs/*.pysig.
import datetime
import os
import random
import re
import sys
import time

# -- Constants: values match CPython 3.14.4 exactly --
print(sys.platform, sys.byteorder, sys.maxunicode)
print(sys.hexversion, sys.api_version, sys.dont_write_bytecode)
print(sys.version_info[0], sys.version_info[1], sys.version_info[3])
print(sys.version.startswith("3.14"))
print(os.name, os.curdir, os.pardir, os.altsep, os.pathsep, os.extsep, os.devnull)
# re flags are IntFlag in CPython (prints as re.ASCII); here int values are compared numerically.
print(int(re.A), int(re.ASCII), int(re.U), int(re.UNICODE), int(re.NOFLAG))
print(datetime.MINYEAR, datetime.MAXYEAR)

# -- Newly added runtime functions --
print(len(os.urandom(16)), type(os.urandom(0)).__name__)
print(os.strerror(2))
print(os.getuid() >= 0, os.geteuid() >= 0)
print(time.time_ns() > 0, time.monotonic_ns() > 0, time.perf_counter_ns() > 0)
print(time.process_time() >= 0.0)
random.seed(7)
print(random.randbytes(12))
print(sys.intern("interned") == "interned")
print(re.purge())

# --- expect ---# --- expect ---
# linux little 1114111
# 51250416 1013 False
# 3 14 final
# True
# posix . .. None : . /dev/null
# 256 256 32 32 0
# 1 9999
# 16 bytes
# No such file or directory
# True True
# True True True
# True
# b'8\xb4\xe6R\xe4M\xa7\xf27\r\x9e&'
# True

# --- expect ---
# linux little 1114111
# 51250416 1013 False
# 3 14 final
# True
# posix . .. None : . /dev/null
# 256 256 32 32 0
# 1 9999
# 16 bytes
# No such file or directory
# True True
# True True True
# True
# b'8\xb4\xe6R\xe4M\xa7\xf27\r\x9e&'
# True
# None
