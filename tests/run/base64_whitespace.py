# base64 decoding skips non-alphabet characters by default (matches CPython validate=False)
#
# Bug: `base64.b64decode(b'YQ==\n')` raised ValueError: invalid base64 character.
# base64 read from files / PEM / HTTP headers **always contains newlines**, so this hit rate
# is very high -- base64 decoding was basically unusable in real use.
#
# CPython docs: with validate=False (default), "neither in the normal base-64
# alphabet nor the alternative alphabet are discarded prior to the padding
# check". Observed:
#   b64decode(b'YQ==\n')   → b'a'
#   b64decode(b'Y Q = =')  → b'a'
#   b64decode(b'!!!')      -> b'' (all discarded)
#   b64decode(b'a')        → Error: number of data characters (1) cannot be
#                            1 more than a multiple of 4
#
# Fix: `continue` (discard) on non-alphabet characters, and raise the same error for `ndata % 4 == 1`.

import base64

print(base64.b64decode(b'YQ=='))
print(base64.b64decode(b'YQ==\n'))
print(base64.b64decode(b'Y Q = ='))
print(base64.b64decode(b'aGVsbG8=\n'))
print(base64.b64decode(b'!!!'))
print(base64.b64encode(b'hello'))
print(base64.b64decode(base64.b64encode(b'roundtrip')))

# --- expect ---
# b'a'
# b'a'
# b'a'
# b'hello'
# b''
# b'aGVsbG8='
# b'roundtrip'
