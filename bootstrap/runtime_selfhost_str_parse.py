# CPython oracle for P1-1c int() and Clinger fast-path float() parsing.
int_texts: list[str] = ["0", "  42  ", "-99", "+1_000_000", "9223372036854775807", "-9223372036854775808"]
for t in int_texts:
    print(int(t))

print(int("0xff", 0), int("0XFF", 16), int("-0o77", 0), int("0b1010_0101", 0), int("z", 36))
print(int("  101  ", 2), int("deadbeef", 16))

float_texts: list[str] = [
    "0",
    "-0.0",
    "42",
    "  3.14159  ",
    "-123.456e-2",
    "+1.5E10",
    "1e22",
    "1e-22",
    "900719925474099",
    "0.000123456789012345",
    "1234567890123456789012345.0",
    "1e300",
    "inf",
    "-inf",
    "nan",
]
for t in float_texts:
    print(repr(float(t)))

bad_ints: list[str] = ["", "abc", "12x"]
for t in bad_ints:
    try:
        print(int(t))
    except ValueError as e:
        print("ierr", str(e))

try:
    print(int("0x10", 10))
except ValueError as e:
    print("ierr_pref", len(str(e)) > 0)

try:
    print(int("1", 1))
except ValueError as e:
    print("iberr", len(str(e)) > 0)

try:
    print(float("not_a_float"))
except ValueError as e:
    print("ferr", str(e))
