# Mixed binary literals, signed C int status, mutable bytes and int64* output.
cimport zlib as z

src = b"\x00\x8b\xff\t\x00\n\"\\"
out = bytes(128)
n: list[int] = [128]
print(z.compress2(out, n, src, len(src), 6) == z.Z_OK)
restored = bytes(len(src))
size: list[int] = [len(src)]
print(z.uncompress(restored, size, out, n[0]), size[0], restored == src)
tiny: list[int] = [1]
print(z.uncompress(bytes(1), tiny, out, n[0]) == z.Z_BUF_ERROR)
print(z.crc32(0, b"123456789", 9))
# --- expect ---
# True
# 0 8 True
# True
# 3421780262
