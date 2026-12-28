from datetime import date, datetime


def value(n: int) -> int:
    print("field", n)
    return n


d = date(2024, 2, 29)
dt = datetime(2024, 2, 29, 1, 2, 3, 456789)
print(dt.replace(), dt.replace(minute=0), dt.replace(microsecond=0))
print(dt.replace(second=value(4), hour=value(12), microsecond=value(1)))
print(datetime(day=value(3), month=value(2), year=value(2001), microsecond=value(7)))
print(date(day=1, year=2024, month=2))
print(d.replace(day=28, year=2023), dt.replace(year=2028))
try:
    print(d.replace(year=-1))
except ValueError:
    print("invalid replacement")
try:
    print(d.replace(month=-1))
except ValueError:
    print("invalid replacement")
try:
    print(d.replace(day=-1))
except ValueError:
    print("invalid replacement")
try:
    print(d.replace(year=2023))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(year=0))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(year=10000))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(hour=-1))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(minute=-1))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(second=-1))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(microsecond=-1))
except ValueError:
    print("invalid replacement")
try:
    print(dt.replace(microsecond=1000000))
except ValueError:
    print("invalid replacement")
try:
    print(d.replace(hour=0))
except TypeError:
    print("not a date field")
try:
    print(d.replace(microsecond=-1))
except TypeError:
    print("not a date field")
print(d, dt)

# --- expect ---
# 2024-02-29 01:02:03.456789 2024-02-29 01:00:03.456789 2024-02-29 01:02:03
# field 4
# field 12
# field 1
# 2024-02-29 12:02:04.000001
# field 3
# field 2
# field 2001
# field 7
# 2001-02-03 00:00:00.000007
# 2024-02-01
# 2023-02-28 2028-02-29 01:02:03.456789
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# invalid replacement
# not a date field
# not a date field
# 2024-02-29 2024-02-29 01:02:03.456789
