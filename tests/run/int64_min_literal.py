# -2^63 is a valid i64 literal and minimum value.
x: i64 = -9223372036854775808
print(x)
print(x < -9223372036854775807)

# --- expect ---
# -9223372036854775808
# True
