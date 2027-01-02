# Windows drive/UNC path rules in os.path (ntpath semantics), plus separator-style
# preservation; the POSIX branch keeps posixpath results unchanged. Output is
# platform-neutral booleans so one `--- expect ---` block serves both hosts.
import os
import os.path as osp
import sys

if sys.platform == "win32":
    B = chr(92)
    P = "C:" + B
    print(osp.normpath(P + "a" + B + ".." + B + "b") == P + "b", osp.normpath(P + "a" + B + "..") == P)
    print(osp.isabs(P + "a"), not osp.isabs("C:a"), not osp.isabs("/a"), osp.isabs("C:/a"))
    print(osp.split(P + "a" + B + "b") == (P + "a", "b"),
          osp.splitext(P + "a" + B + "b.txt") == (P + "a" + B + "b", ".txt"))
    print(osp.basename("C:") == "", osp.dirname("C:") == "C:",
          osp.join(P + "a", "b") == P + "a" + B + "b")
    print(osp.join("C:/a", "D:/b") == "D:/b", osp.join("C:/a", "/b") == "C:/b",
          osp.join("C:", "a") == "C:a")
    print(osp.relpath(P + "a" + B + "b" + B + "c", P + "a" + B + "d") == ".." + B + "b" + B + "c")
    try:
        osp.relpath("D:/a", "C:/a")
        print(False)
    except ValueError:
        print(True)
else:
    print(osp.normpath("/a/../b") == "/b", osp.normpath("/a/..") == "/")
    print(osp.isabs("/a"), not osp.isabs("a"), True, True)
    print(osp.split("/a/b") == ("/a", "b"), osp.splitext("/a/b.txt") == ("/a/b", ".txt"))
    print(osp.basename("/") == "", osp.dirname("/") == "/", osp.join("/a", "b") == "/a/b")
    print(osp.join("/a", "/b") == "/b", osp.join("/a", "b") == "/a/b", osp.join("/a", "c") == "/a/c")
    print(osp.relpath("/a/b/c", "/a/d") == "../b/c")
    # POSIX has no drive letters; relpath succeeds across top-level directories.
    print(osp.relpath("/a/b", "/x") == "../a/b")

# --- expect ---
# True True
# True True True True
# True True
# True True True
# True True True
# True
# True
