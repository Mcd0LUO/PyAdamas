# os.stat_result nanosecond time fields: st_atime_ns / st_mtime_ns / st_ctime_ns.
import os
import shutil
import tempfile

tmp = tempfile.mkdtemp(prefix="pya_stat_ns_")
path = tmp + "/f.txt"
h = open(path, "w")
h.write("x")
h.close()
try:
    st = os.stat(path)
    print("ns_positive", st.st_atime_ns > 0, st.st_mtime_ns > 0, st.st_ctime_ns > 0)
    print("atime_sec", st.st_atime_ns // 1000000000 == st.st_atime // 1)
    print("mtime_sec", st.st_mtime_ns // 1000000000 == st.st_mtime // 1)
    print("ctime_sec", st.st_ctime_ns // 1000000000 == st.st_ctime // 1)
    print("ns_nonneg_mod", st.st_atime_ns % 1000000000 >= 0, st.st_mtime_ns % 1000000000 >= 0, st.st_ctime_ns % 1000000000 >= 0)
    print("basic_fields", st.st_size == 1, st.st_mode & 61440 == 32768)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("cleaned", not os.path.exists(tmp))
# --- expect ---
# ns_positive True True True
# atime_sec True
# mtime_sec True
# ctime_sec True
# ns_nonneg_mod True True True
# basic_fields True True
# cleaned True
