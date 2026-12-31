# Truncated UTF-8 spans cover all trailing bytes for both replace and strict errors.
for b in (b"\xe2\x82", b"\xf0\x9f\x92", b"\xe2"):
    print("rep", b.decode("utf-8", "replace"))
    try:
        b.decode("utf-8")
    except UnicodeDecodeError as e:
        print(str(e))
# --- expect ---
# rep �
# 'utf-8' codec can't decode bytes in position 0-1: unexpected end of data
# rep �
# 'utf-8' codec can't decode bytes in position 0-2: unexpected end of data
# rep �
# 'utf-8' codec can't decode byte 0xe2 in position 0: unexpected end of data
