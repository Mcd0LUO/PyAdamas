# Every byte other than CR/LF, including a UTF-8 separator sequence, is data.
def show(value: bytes) -> None:
    plain: list[bytes] = value.splitlines()
    kept: list[bytes] = value.splitlines(keepends=True)
    print([p.hex() for p in plain], [p.hex() for p in kept])
    print([len(p) for p in kept], b"".join(kept) == value)


show(b"")
show(b"a\r\nb\nc\r")
show(b"\r\n\n\r\r\n")
show(b"\x00\x0b\x0c\x1c\x1d\x1e\x85\xc2\x85\xe2\x80\xa8\xe2\x80\xa9")
show(b"\xff\r\x80\n\xc2\r\n\xe2\x80")
show("中\u2028π\x85🙂\n".encode())
line_bytes: list[int] = []
for i in range(256):
    byte = bytes([i])
    if byte.splitlines() == [b""]:
        line_bytes.append(i)
    assert byte.splitlines(True) == [byte]
print(line_bytes)

# --- expect ---
# [] []
# [] True
# ['61', '62', '63'] ['610d0a', '620a', '630d']
# [3, 2, 2] True
# ['', '', '', ''] ['0d0a', '0a', '0d', '0d0a']
# [2, 1, 1, 2] True
# ['000b0c1c1d1e85c285e280a8e280a9'] ['000b0c1c1d1e85c285e280a8e280a9']
# [15] True
# ['ff', '80', 'c2', 'e280'] ['ff0d', '800a', 'c20d0a', 'e280']
# [2, 2, 3, 2] True
# ['e4b8ade280a8cf80c285f09f9982'] ['e4b8ade280a8cf80c285f09f99820a']
# [15] True
# [10, 13]
