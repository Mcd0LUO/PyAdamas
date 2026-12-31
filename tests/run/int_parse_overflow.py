# int(str, base) accepts the full int64 range and rejects out-of-range values instead of wrapping.
for s in ("9223372036854775807", "-9223372036854775808",
          "+9223372036854775807", "0x7fffffffffffffff"):
    print("ok", s, int(s, 0))
for s in ("9223372036854775808", "-9223372036854775809",
          "0x8000000000000000", "18446744073709551616"):
    try:
        int(s, 0)
        print("bad", s)
    except OverflowError as e:
        print("overflow", s, str(e))
print("dec_min", int("-9223372036854775808"))
print("dec_min_base", int("-9223372036854775808", 10))
# --- expect ---
# ok 9223372036854775807 9223372036854775807
# ok -9223372036854775808 -9223372036854775808
# ok +9223372036854775807 9223372036854775807
# ok 0x7fffffffffffffff 9223372036854775807
# overflow 9223372036854775808 int too large to convert to int64
# overflow -9223372036854775809 int too large to convert to int64
# overflow 0x8000000000000000 int too large to convert to int64
# overflow 18446744073709551616 int too large to convert to int64
# dec_min -9223372036854775808
# dec_min_base -9223372036854775808
