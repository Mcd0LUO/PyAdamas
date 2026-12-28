from datetime import date, datetime, timedelta


def bad_year(y: int) -> None:
    try:
        print(date(y, 1, 1))
    except ValueError:
        print("invalid date year")
    try:
        print(datetime(y, 12, 31, microsecond=42))
    except ValueError:
        print("invalid datetime year")


bad_year(0)
bad_year(-1)
bad_year(10000)
print(date(1, 1, 1).weekday(), date(9999, 12, 31).isoweekday())
print(datetime(1, 1, 1), datetime(9999, 12, 31, 23, 59, 59, 999999))
try:
    print(date(9999, 12, 31) + timedelta(days=1))
except OverflowError:
    print("overflow")
try:
    print(date(1, 1, 1) - timedelta(days=1))
except OverflowError:
    print("overflow")
try:
    print(datetime(1, 1, 1) - timedelta(microseconds=1))
except OverflowError:
    print("overflow")
try:
    print(datetime(9999, 12, 31, 23, 59, 59, 999999) + timedelta(microseconds=1))
except OverflowError:
    print("overflow")
try:
    print(datetime(2000, 1, 1) + timedelta(days=999999999))
except OverflowError:
    print("overflow")
try:
    print(datetime(2000, 1, 1) - timedelta(days=999999999))
except OverflowError:
    print("overflow")
try:
    print(datetime(1900, 2, 29))
except ValueError:
    print("invalid field")
try:
    print(datetime(2024, 1, 1, microsecond=-1))
except ValueError:
    print("invalid field")
try:
    print(datetime(2024, 1, 1, 0, 0, 0, 1000000))
except ValueError:
    print("invalid field")
print(date(1, 1, 1) + timedelta(days=3652058))

# --- expect ---
# invalid date year
# invalid datetime year
# invalid date year
# invalid datetime year
# invalid date year
# invalid datetime year
# 0 5
# 0001-01-01 00:00:00 9999-12-31 23:59:59.999999
# overflow
# overflow
# overflow
# overflow
# overflow
# overflow
# invalid field
# invalid field
# invalid field
# 9999-12-31
