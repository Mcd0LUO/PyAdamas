# `bytes.hex()`: two lowercase hex digits per byte.
#
# Same family as swapcase / partition: type checking passed all along, lowering kept missing it.
# Implementation: added `RtFn::BytesHex` + runtime `pa_bytes_hex` (two lowercase hex digits per byte).
print(b'abc'.hex())
print(b''.hex())
print(bytes([0, 1, 255]).hex())
print(b'Hello, World!'.hex())

# Round-trip with decode
print(bytes([104, 105]).hex(), bytes([104, 105]).decode())

# --- expect ---
# 616263
# 
# 0001ff
# 48656c6c6f2c20576f726c6421
# 6869 hi
