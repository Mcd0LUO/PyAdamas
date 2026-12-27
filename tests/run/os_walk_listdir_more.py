# os.walk sibling order and set (list form returned), os.listdir() default ".", common os/os.path keyword arguments.
import os
import shutil
import tempfile

tmp = tempfile.mkdtemp()
try:
    base = tmp + "/root"
    os.mkdir(base)
    os.mkdir(base + "/b_dir")
    os.mkdir(base + "/a_dir")
    os.mkdir(base + "/c_dir")
    os.mkdir(base + "/中文目录")
    os.mkdir(base + "/a_dir/sub1")
    os.mkdir(base + "/b_dir/sub2")
    os.mkdir(base + "/中文目录/内层")
    f1 = open(base + "/note.txt", "w")
    f1.write("hello kw")
    f1.close()
    f2 = open(base + "/a_dir/a.txt", "w")
    f2.write("a")
    f2.close()
    f3 = open(base + "/中文目录/文件.txt", "w")
    f3.write("文")
    f3.close()

    entries = list(os.walk(base))
    print("walk_list", isinstance(entries, list), len(entries))
    # Each directory's direct subdirectories must appear in the same order as that level's dirs list (independent of filesystem enumeration order).
    order_ok = True
    for r0, d0, f0 in entries:
        childs = []
        for r2, _, _ in entries:
            if os.path.dirname(r2) == r0 and r2 != r0:
                childs.append(os.path.basename(r2))
        if childs != d0:
            order_ok = False
    print("walk_sibling_order", order_ok)

    # Sorted by relative path, print (relative root, sorted dir names, sorted file names) for cross-platform determinism.
    rows = []
    for r0, d0, f0 in entries:
        rel = os.path.relpath(r0, base).replace("\\", "/")
        rows.append(rel + "|" + ",".join(sorted(d0)) + "|" + ",".join(sorted(f0)))
    rows.sort()
    for row in rows:
        print("node", row)
    wk = list(os.walk(top=base))
    print("walk_kw", len(wk) == len(entries) and isinstance(wk[0][1], list) and isinstance(wk[0][2], list))

    cwd0 = os.getcwd()
    os.chdir(base)
    try:
        l_def = sorted(os.listdir())
        l_dot = sorted(os.listdir("."))
        l_kw = sorted(os.listdir(path=base))
        print("listdir_default", l_def == l_dot and l_def == l_kw and "note.txt" in l_def)
    finally:
        os.chdir(cwd0)
    print("listdir_kw_cwd_restored", sorted(os.listdir(path=".")) == sorted(os.listdir(".")))

    os.mkdir(path=base + "/kw_mkdir")
    os.rename(src=base + "/kw_mkdir", dst=base + "/kw_renamed")
    st = os.stat(path=base + "/kw_renamed")
    print("kw_mk_rename_stat", st.st_nlink >= 1 and os.path.exists(path=base + "/kw_renamed") and os.path.isdir(s=base + "/kw_renamed"))
    os.rmdir(path=base + "/kw_renamed")
    print("kw_rmdir", not os.path.exists(path=base + "/kw_renamed"))

    fd = os.open(path=base + "/note.txt", flags=os.O_RDONLY)
    data = os.read(fd, 8)
    os.close(fd)
    print("kw_open_read", data == b"hello kw")
    print("kw_stat_file", os.stat(path=base + "/note.txt").st_size == 8 and os.path.isfile(path=base + "/note.txt") and os.path.islink(path=base + "/note.txt") == False)
    os.remove(path=base + "/note.txt")
    print("kw_remove", not os.path.exists(path=base + "/note.txt"))
    print("getenv_kw", os.getenv(key="PYADAMAS_DEFINITELY_MISSING_KEY_7B21", default="dflt_val") == "dflt_val")
    print("isabs_kw", os.path.isabs(s="abc") == os.path.isabs("abc"))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print("tmp_cleaned", not os.path.exists(tmp))
# --- expect ---
# walk_list True 8
# walk_sibling_order True
# node .|a_dir,b_dir,c_dir,中文目录|note.txt
# node a_dir/sub1||
# node a_dir|sub1|a.txt
# node b_dir/sub2||
# node b_dir|sub2|
# node c_dir||
# node 中文目录/内层||
# node 中文目录|内层|文件.txt
# walk_kw True
# listdir_default True
# listdir_kw_cwd_restored True
# kw_mk_rename_stat True
# kw_rmdir True
# kw_open_read True
# kw_stat_file True
# kw_remove True
# getenv_kw True
# isabs_kw True
# tmp_cleaned True
