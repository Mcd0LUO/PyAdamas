def dec(b: bytes, enc: str, err: str) -> str:
    try:
        s: str = b.decode(enc, err)
        return "OK:" + s + "|len=" + str(len(s)) + "|bytes=" + str(len(s.encode())) + "|list=" + str(len(list(s)))
    except UnicodeDecodeError as e:
        return "UD:" + type(e).__name__ + ":" + str(e)
    except LookupError as e:
        return "LE:" + type(e).__name__ + ":" + str(e)
    except TypeError as e:
        return "TE:" + type(e).__name__ + ":" + str(e)

def enc(s: str, enc: str, err: str) -> str:
    try:
        b: bytes = s.encode(enc, err)
        return "OK:" + b.hex()
    except UnicodeEncodeError as e:
        return "UE:" + type(e).__name__ + ":" + str(e)
    except LookupError as e:
        return "LE:" + type(e).__name__ + ":" + str(e)

print(b"".decode("no-such-codec") == "")
print(dec(b"hello", "utf-8", "strict"))
print(dec(b"hello", "UTF_8", "strict"))
print(dec("é中".encode("utf-8"), "utf-8", "strict"))
print(dec("é".encode("latin-1"), "latin-1", "strict"))
print(dec(b"caf\xe9", "latin-1", "strict"))
print(dec(b"caf\xe9", "us-ascii", "strict"))
print(dec(b"caf\xe9", "ascii", "ignore"))
print(dec(b"caf\xe9", "ascii", "replace"))
print(dec(b"\xff", "utf-8", "strict"))
print(dec(b"\xff", "utf-8", "ignore"))
print(dec(b"\xff", "utf-8", "replace"))
print(dec(b"\xe4\xb8", "utf-8", "strict"))
print(dec(b"\xc3\x28", "utf-8", "replace"))
print(dec(b"abc", "no-such-codec", "strict"))
print(dec(b"abc", "utf-8", "bogus-handler"))
print(dec(b"\xff", "utf-8", "bogus-handler"))
print(enc("é中", "utf-8", "strict"))
print(enc("é中", "ascii", "strict"))
print(enc("é中", "ascii", "replace"))
print(enc("é中", "ascii", "ignore"))
print(enc("éé", "ascii", "strict"))
print(enc("é中", "latin-1", "replace"))
print(enc("é中", "no-such-codec", "strict"))
print(enc("abc", "utf-8", "bogus-handler"))

# --- expect ---
# True
# OK:hello|len=5|bytes=5|list=5
# OK:hello|len=5|bytes=5|list=5
# OK:é中|len=2|bytes=5|list=2
# OK:é|len=1|bytes=2|list=1
# OK:café|len=4|bytes=5|list=4
# UD:UnicodeDecodeError:'ascii' codec can't decode byte 0xe9 in position 3: ordinal not in range(128)
# OK:caf|len=3|bytes=3|list=3
# OK:caf�|len=4|bytes=6|list=4
# UD:UnicodeDecodeError:'utf-8' codec can't decode byte 0xff in position 0: invalid start byte
# OK:|len=0|bytes=0|list=0
# OK:�|len=1|bytes=3|list=1
# UD:UnicodeDecodeError:'utf-8' codec can't decode bytes in position 0-1: unexpected end of data
# OK:�(|len=2|bytes=4|list=2
# LE:LookupError:unknown encoding: no-such-codec
# OK:abc|len=3|bytes=3|list=3
# LE:LookupError:unknown error handler name 'bogus-handler'
# OK:c3a9e4b8ad
# UE:UnicodeEncodeError:'ascii' codec can't encode characters in position 0-1: ordinal not in range(128)
# OK:3f3f
# OK:
# UE:UnicodeEncodeError:'ascii' codec can't encode characters in position 0-1: ordinal not in range(128)
# OK:e93f
# LE:LookupError:unknown encoding: no-such-codec
# OK:616263
