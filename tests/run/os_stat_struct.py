# os.stat / os.lstat (C part): built-in record object os.stat_result.
# Byte-identical to CPython 3.14.4 (size, S_ISREG/S_ISDIR bit tests, nlink/uid, OSError text).
# Note: unknown attribute `st.st_bogus` fails **at compile time** here (message identical to CPython's runtime
# AttributeError text), so it is not in the runtime parity checks.
import os

path = '/tmp/s2_stat_test.txt'
f = open(path, 'w')
f.write('hello stat')
f.close()
st = os.stat(path)
print(st.st_size)
print(st.st_mode & 61440 == 32768)
print(st.st_nlink >= 1)
print(st.st_uid == os.getuid())
st2 = os.lstat('/tmp')
print(st2.st_mode & 61440 == 16384)
try:
    os.stat('/nonexistent/x')
except OSError as e:
    print('OSError:', e)

# --- expect ---
# 10
# True
# True
# True
# True
# OSError: [Errno 2] No such file or directory: '/nonexistent/x'
