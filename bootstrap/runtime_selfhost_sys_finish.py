import sys

print(1, 2, None, True, False, 3.5, "hi")
print("a", "b", sep="-")
print("end", end="!\n")
print(b"abc", b"a'b", b'a"b', b"a\nb\tc\\d", b"\x00\xff")
print(len(sys.argv) >= 1, len(sys.executable) > 0)
print(sys.getrecursionlimit())
sys.setrecursionlimit(2000)
print(sys.getrecursionlimit())
sys.setrecursionlimit(1000)
print(sys.getrecursionlimit())
fi = sys.float_info
print(fi.dig, fi.mant_dig, fi.max_exp, fi.max_10_exp, fi.min_exp, fi.min_10_exp, fi.radix)
