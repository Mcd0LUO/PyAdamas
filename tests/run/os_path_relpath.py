# os.path.relpath: CPython posixpath semantics (abspath normalization + common component prefix).
# Covers absolute/relative, common prefix, going up, root, ".", empty start.
import os

print(os.path.relpath("/a/b/c", "/a/b"))
print(os.path.relpath("a/b", "a"))
print(os.path.relpath("/a/b", "/a/b/c"))
print(os.path.relpath("/", "/a"))
print(os.path.relpath("/a/./b//c", "/a/b"))
print(os.path.relpath(".", "."))
print(os.path.relpath(os.getcwd(), os.getcwd()))
print(os.path.relpath("x/y", ""))
print(os.path.relpath(os.path.join(os.getcwd(), "nested/deep"), os.getcwd()))
print(os.path.relpath("/x/y", "/x/y"))
try:
    os.path.relpath("", ".")
except ValueError as e:
    print("ValueError", e)
# --- expect ---
# c
# b
# ..
# ..
# c
# .
# .
# x/y
# nested/deep
# .
# ValueError no path specified
