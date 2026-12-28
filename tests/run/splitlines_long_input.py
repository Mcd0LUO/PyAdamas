# Exercise list growth, repeated UTF-8 separators, and boundaries at the end of a slice.
unit = "α\r\n🙂\u2028\x85尾\x1c"
text = unit * 8192
plain = text.splitlines()
kept = text.splitlines(True)
print(len(plain), len(kept), plain[:4], plain[-4:])
print("".join(kept) == text, "".join(plain) == "α🙂尾" * 8192)
wide = "中" * 16384 + "\r\n" + "x" * 16384 + "\u2029"
print([len(line) for line in wide.splitlines(keepends=True)])
print([len(line) for line in wide.splitlines()])
raw = bytes([255, 13, 10, 0, 133, 11, 10]) * 8192 + bytes([226, 128])
rows = raw.splitlines(True)
print(len(rows), rows[-1].hex(), b"".join(rows) == raw)
padded = "a" * 8192 + "\r\n" + "b" * 8192
print(len(padded[:8193].splitlines(True)[0]), len(padded[8193:].splitlines()[0]))

# --- expect ---
# 32768 32768 ['α', '🙂', '', '尾'] ['α', '🙂', '', '尾']
# True True
# [16386, 16385]
# [16384, 16384]
# 16385 e280 True
# 8193 0
