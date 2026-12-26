# All-None list literal infers as list[unknown]: placeholder container idiom no longer false-errors.
# Note: this does not relax checks on real Optional -- see tests/strict/narrow_optional_still_errors.py.
table = [None] * 4
table[1] = 7
print(table[1] + 1)

pair = [None, None]
pair[0] = 3
print(pair[0] * 2)

# --- expect ---
# 8
# 6
