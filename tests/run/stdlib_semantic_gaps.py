# Semantic gap regression for pure-Python stdlib modules (struct / heapq / fnmatch / glob /
# base64).
# Expectations come from CPython 3.14 comparison; directory fixtures are self-created and self-cleaned.
import base64
import fnmatch
import glob
import heapq
import os
import struct


def text(raw: bytes) -> str:
    return raw.decode("latin-1").replace("\x00", "")


# -- struct: repeated-count fields unpack one by one, '@' count items aligned by base type --
print("d2le", struct.unpack("<2d", struct.pack("<2d", 1.5, 2.5)))
print("d2be", struct.unpack(">2d", struct.pack(">2d", -2.25, 0.5)))
print("d2at", struct.unpack("@2d", struct.pack("@2d", 3.5, -1.25)))
print("f2", struct.unpack("<2f", struct.pack("<2f", 1.5, -2.5)))
print("d3len", len(struct.unpack(">3d", struct.pack(">3d", 1.0, 2.0, 3.0))))
c4 = struct.unpack(">4c", b"abcd")
print("c4len", len(c4))
print("c4", text(c4[0]), text(c4[1]), text(c4[2]), text(c4[3]))
c2 = struct.unpack("@2c", b"xy")
print("c2", len(c2), text(c2[0]), text(c2[1]))
print("i2", struct.unpack(">2i", struct.pack(">2i", 7, 8)))
print("q2", struct.unpack(">2q", struct.pack(">2q", -2, 5000000000)))
print("at", struct.calcsize("@b2i"), struct.calcsize("@h3i"),
      struct.calcsize("@b2d"), struct.calcsize("@b4c"))
print("atpack", struct.pack("@h3i", 1, 2, 3, 4).hex())
print("atround", struct.unpack("@h3i", struct.pack("@h3i", 1, 2, 3, 4)))
print("aturound", struct.unpack("@b2i", struct.pack("@b2i", 1, 2, 3)))
for t in struct.iter_unpack("<2d",
                            struct.pack("<2d", 1.0, 2.0)
                            + struct.pack("<2d", 3.0, 4.0)):
    print("iter", t)


# -- heapq: key= ties keep input order (stable) --
def klen(s: str) -> int:
    return len(s)


words = ["a1", "a2", "b", "ccc"]
print("nl_key", heapq.nlargest(3, words, key=klen))
print("ns_key", heapq.nsmallest(3, words, key=klen))
print("nl_key_all", heapq.nlargest(4, words, key=klen))
print("ns_key_all", heapq.nsmallest(4, words, key=klen))


# -- fnmatch: character classes starting with ']' ('[]]' / '[!]]' / '[]a]') --
names = ["a", "b", "]", "[", "^", "!", "-"]
print("fn_br", [n for n in names if fnmatch.fnmatchcase(n, "[]]")])
print("fn_notbr", [n for n in names if fnmatch.fnmatchcase(n, "[!]]")])
print("fn_bra", [n for n in names if fnmatch.fnmatchcase(n, "[]a]")])
print("fn_caret", [n for n in names if fnmatch.fnmatchcase(n, "[^a]")])


# -- glob: ** skips hidden entries, keeps directory prefix trailing '/', trailing '/' matches dirs only --
root = "/tmp/pa_stdlib_gaps_" + str(os.getpid())
os.mkdir(root)
os.mkdir(root + "/a")
os.mkdir(root + "/a/.hid")
os.mkdir(root + "/a/sub")
os.mkdir(root + "/b")
for n in ["a/x", "a/sub/y", "a/.hidden", "a/.hid/z", "b/w", "top"]:
    f = open(root + "/" + n, "w")
    f.write("x")
    f.close()


def rel(patterns: list[str], recursive: bool = False) -> list[str]:
    out: list[str] = []
    for p in sorted(glob.glob(root + "/" + patterns[0], recursive=recursive)):
        out.append(p[len(root) + 1:])
    return out


print("g_star", rel(["*"]))
print("g_a", rel(["a/*"]))
print("g_rec", rel(["**"], True))
print("g_rec_star", rel(["**/*"], True))
print("g_a_rec", rel(["a/**"], True))
print("g_a_rec_slash", rel(["a/**/"], True))
print("g_trailing", rel(["*/"]))
print("g_a_trailing", rel(["a/*/"]))
print("g_hidden_rec", rel(["**/.*"], True))

# -- base64: b16 uppercase output/default uppercase alphabet, b32 padding validation --
print("b16", base64.b16encode(b"foo"))
print("b16dec", base64.b16decode(b"666F6F"))
print("b16fold", base64.b16decode(b"666f6f", True))
try:
    base64.b16decode(b"666f6f")
except Exception as e:
    print("b16lc", type(e).__name__, e)
print("b32", base64.b32encode(b"hi"), base64.b32decode(b"NBUQ===="))
print("b32cf", base64.b32decode(b"nbuq====", True))
for bad in [b"NBUQ", b"NBUQ=====", b"nbuq===="]:
    try:
        base64.b32decode(bad)
        print("b32bad", bad, "no error")
    except Exception as e:
        print("b32bad", type(e).__name__, e)

os.remove(root + "/a/x")
os.remove(root + "/a/sub/y")
os.remove(root + "/a/.hidden")
os.remove(root + "/a/.hid/z")
os.remove(root + "/b/w")
os.remove(root + "/top")
os.rmdir(root + "/a/.hid")
os.rmdir(root + "/a/sub")
os.rmdir(root + "/a")
os.rmdir(root + "/b")
os.rmdir(root)

# --- expect ---
# d2le (1.5, 2.5)
# d2be (-2.25, 0.5)
# d2at (3.5, -1.25)
# f2 (1.5, -2.5)
# d3len 3
# c4len 4
# c4 a b c d
# c2 2 x y
# i2 (7, 8)
# q2 (-2, 5000000000)
# at 12 16 24 5
# atpack 01000000020000000300000004000000
# atround (1, 2, 3, 4)
# aturound (1, 2, 3)
# iter (1.0, 2.0)
# iter (3.0, 4.0)
# nl_key ['ccc', 'a1', 'a2']
# ns_key ['b', 'a1', 'a2']
# nl_key_all ['ccc', 'a1', 'a2', 'b']
# ns_key_all ['b', 'a1', 'a2', 'ccc']
# fn_br [']']
# fn_notbr ['a', 'b', '[', '^', '!', '-']
# fn_bra ['a', ']']
# fn_caret ['a', '^']
# g_star ['a', 'b', 'top']
# g_a ['a/sub', 'a/x']
# g_rec ['', 'a', 'a/sub', 'a/sub/y', 'a/x', 'b', 'b/w', 'top']
# g_rec_star ['a', 'a/sub', 'a/sub/y', 'a/x', 'b', 'b/w', 'top']
# g_a_rec ['a/', 'a/sub', 'a/sub/y', 'a/x']
# g_a_rec_slash ['a/', 'a/sub/']
# g_trailing ['a/', 'b/']
# g_a_trailing ['a/sub/']
# g_hidden_rec ['a/.hid', 'a/.hidden']
# b16 b'666F6F'
# b16dec b'foo'
# b16fold b'foo'
# b16lc Error Non-base16 digit found
# b32 b'NBUQ====' b'hi'
# b32cf b'hi'
# b32bad Error Incorrect padding
# b32bad Error Incorrect padding
# b32bad Error Non-base32 digit found
