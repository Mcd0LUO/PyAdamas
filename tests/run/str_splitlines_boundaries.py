# Python text boundaries include C0 separators, NEL, LS and PS, not all whitespace.
print("a\vb\u2028c".splitlines())
print("".splitlines(), "".splitlines(True), "plain".splitlines())
print("\r\n\n\r\r\nend\r".splitlines())
print("\r\n\n\r\r\nend\r".splitlines(keepends=True))
print("x\ny\r\n".splitlines(False), "x\ny\r\n".splitlines(True))
breaks = [10, 11, 12, 13, 28, 29, 30, 133, 8232, 8233]
for cp in breaks:
    br = chr(cp)
    value = br + "π中" + br + br + "🙂" + br
    pieces: list[str] = value.splitlines()
    kept: list[str] = value.splitlines(keepends=True)
    print(cp, pieces, len(kept), len(kept[1]), kept[1].encode().hex(), "".join(kept) == value)
for cp in [0, 9, 27, 31, 32, 132, 134, 160, 266, 8195, 8231, 8234, 12288, 128578]:
    value = "界" + chr(cp) + "é"
    assert value.splitlines() == [value]
    assert value.splitlines(True) == [value]
mixed = "π\x00\x1c中\x85\u2028é\u2029\r\n尾"
print([part.encode().hex() for part in mixed.splitlines()])
print([part.encode().hex() for part in mixed.splitlines(True)])

s = "a\vb\fc\x1cd\x1de\x1ef\x85g\u2028h\u2029i"
print(s.splitlines(True))
print(s.encode().splitlines(keepends=True))
print(b"a\r\nb\rc\n".splitlines(keepends=True))
print(b"a\nb".splitlines() == [b"a", b"b"])
print(b"a\nb".splitlines() == ["a", "b"])
print(repr("\x00\x0b\x0c\x1f\x7f\x80\x85\x9f\u2028\u2029"))
print(len(repr("\v" * 16384)))

# --- expect ---
# ['a', 'b', 'c']
# [] [] ['plain']
# ['', '', '', '', 'end']
# ['\r\n', '\n', '\r', '\r\n', 'end\r']
# ['x', 'y'] ['x\n', 'y\r\n']
# 10 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad0a True
# 11 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad0b True
# 12 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad0c True
# 13 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad0d True
# 28 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad1c True
# 29 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad1d True
# 30 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ad1e True
# 133 ['', 'π中', '', '🙂'] 4 3 cf80e4b8adc285 True
# 8232 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ade280a8 True
# 8233 ['', 'π中', '', '🙂'] 4 3 cf80e4b8ade280a9 True
# ['cf8000', 'e4b8ad', '', 'c3a9', '', 'e5b0be']
# ['cf80001c', 'e4b8adc285', 'e280a8', 'c3a9e280a9', '0d0a', 'e5b0be']
# ['a\x0b', 'b\x0c', 'c\x1c', 'd\x1d', 'e\x1e', 'f\x85', 'g\u2028', 'h\u2029', 'i']
# [b'a\x0bb\x0cc\x1cd\x1de\x1ef\xc2\x85g\xe2\x80\xa8h\xe2\x80\xa9i']
# [b'a\r\n', b'b\r', b'c\n']
# True
# False
# '\x00\x0b\x0c\x1f\x7f\x80\x85\x9f\u2028\u2029'
# 65538
