# CPython oracle for P2-02 POSIX os.path and Path pure string helpers.
import os
from pathlib import Path

paths = [
    "",
    "/",
    "//",
    "///",
    ".",
    "..",
    "a",
    "a/b",
    "a/b/",
    "a/b///",
    "/a/b/c.txt",
    "/a/b/c.tar.gz",
    "/a/b/.bashrc",
    "/a/b/..hidden",
    "/a/b/file.",
    "/a.b/c",
    "/a.b/c/",
    "dir/sub/../../file.py",
    "//server/share/dir/../file",
    "///a//b/./c/../d/e/f",
    "../../a/b/../c/./d",
    "a/b/c/../../../..",
    "a/b/c/../../../",
    "/../a/b/../c",
    "/./././",
    "./././",
    "/very/long/path/with/many/segments/file.name.ext",
]

for p in paths:
    root, ext = os.path.splitext(p)
    head, tail = os.path.split(p)
    print(
        os.path.isabs(p),
        os.path.basename(p),
        os.path.dirname(p),
        head,
        tail,
        root,
        ext,
        os.path.normpath(p),
    )

empty_paths: list[str] = []
print(os.path.commonprefix(empty_paths))
print(os.path.commonprefix(["/usr/lib/python"]))
print(os.path.commonprefix(["/usr/lib", "/usr/local/bin", "/usr/libexec"]))
print(os.path.commonprefix(["abcdefghi", "abcdefxyz", "abcdef123"]))
print(os.path.commonprefix(["short", "shorter"]))

pure_cases = [
    "/usr/local/bin/python3.14",
    "/tmp/archive.tar.gz",
    "/home/user/.bashrc",
    "/home/user/plainname",
    "/home/user/dir/trailing/",
    "/home/user/file.",
    "/",
    "relative/path/to/data.csv",
]
for raw in pure_cases:
    pp = Path(raw)
    print(pp.name, pp.suffix, pp.stem)
