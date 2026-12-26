# bytes.capitalize / title / swapcase: typecheck and lowering previously lacked them.
print(b"hello world".capitalize())
print(b"hello world".title())
print(b"aB".swapcase())
print(b"ABC".lower())
print(b"abc".upper())

# --- expect ---
# b'Hello world'
# b'Hello World'
# b'Ab'
# b'abc'
# b'ABC'
