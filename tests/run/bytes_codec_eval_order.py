calls: list[str] = []

def mk() -> list[int]:
    calls.append("mk")
    return [1, 2]

def enc_arg() -> str:
    calls.append("enc")
    return "utf-8"

def err_arg() -> str:
    calls.append("err")
    return "strict"

calls.clear()
b1: bytes = bytes(mk())
print("ctor", calls, b1.hex())

calls.clear()
s1: str = b"abc".decode(encoding=enc_arg())
print("decode_kw", calls, s1)

calls.clear()
e1: bytes = "abc".encode(encoding=enc_arg(), errors=err_arg())
print("encode_kw1", calls, e1.hex())

calls.clear()
e2: bytes = "abc".encode(errors=err_arg(), encoding=enc_arg())
print("encode_kw2", calls, e2.hex())

calls.clear()
try:
    b2: bytes = bytes(mk(), enc_arg())
    print("unexpected", b2)
except TypeError as e:
    print("ctor_two_pos", calls, type(e).__name__, str(e))

try:
    b"abc".decode("utf-8", encoding="ascii")
except TypeError as e:
    print("dup_pos_kw", type(e).__name__, str(e))

try:
    b"abc".decode("bad", "strict", "extra")
except TypeError as e:
    print("too_many", type(e).__name__, str(e))

try:
    "abc".encode("bad-codec")
except LookupError as e:
    print("enc_le", type(e).__name__, str(e))

# --- expect ---
# ctor ['mk'] 0102
# decode_kw ['enc'] abc
# encode_kw1 ['enc', 'err'] 616263
# encode_kw2 ['err', 'enc'] 616263
# ctor_two_pos ['mk', 'enc'] TypeError encoding without a string argument
# dup_pos_kw TypeError argument for decode() given by name ('encoding') and position (1)
# too_many TypeError decode() takes at most 2 arguments (3 given)
# enc_le LookupError unknown encoding: bad-codec
