# fnmatch matching contract (expectations from a real CPython run).
# Note: translate()'s regex text does not match CPython 3.14 literally (CPython uses \z and atomic groups
# (?>.*?b), pa's re uses \Z and no atomic groups); only the **matching result** observable semantics are pinned here.
import fnmatch

names = ["a.txt", "abc", "ax", "bx", "cx", "a[", "x\\y", "", ".hidden"]
npat = ["*.txt", "a?c", "[abc]x", "[!abc]x", "[a-z]*", "[]]", "abc[", "a*b*c",
        "*", "?", "[[]x", "**", "x\\y", "a[!]", "a[^b]c"]
for p in npat:
    print(p, len(fnmatch.filter(names, p)))
    hits: list[int] = []
    k = 0
    while k < len(names):
        if fnmatch.fnmatchcase(names[k], p):
            hits.append(k)
        k += 1
    print(hits)

# --- expect ---
# *.txt 1
# [0]
# a?c 1
# [1]
# [abc]x 3
# [2, 3, 4]
# [!abc]x 0
# []
# [a-z]* 7
# [0, 1, 2, 3, 4, 5, 6]
# []] 0
# []
# abc[ 0
# []
# a*b*c 1
# [1]
# * 9
# [0, 1, 2, 3, 4, 5, 6, 7, 8]
# ? 0
# []
# [[]x 0
# []
# ** 9
# [0, 1, 2, 3, 4, 5, 6, 7, 8]
# x\y 1
# [6]
# a[!] 0
# []
# a[^b]c 1
# [1]
