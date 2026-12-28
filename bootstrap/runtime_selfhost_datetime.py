# CPython oracle for P2-04 datetime and timedelta pure arithmetic kernels.
from datetime import date, datetime, timedelta

dates = [
    date(1, 1, 1),
    date(1970, 1, 1),
    date(1999, 12, 31),
    date(2000, 2, 29),
    date(2024, 2, 29),
    date(2100, 2, 28),
    date(2400, 2, 29),
    date(9999, 12, 31),
]
for d in dates:
    print(d.year, d.month, d.day, d.weekday(), d.isoweekday(), d.isoformat())

dts = [
    datetime(1, 1, 1, 0, 0, 0, 0),
    datetime(1969, 12, 31, 23, 59, 59, 999999),
    datetime(1970, 1, 1, 0, 0, 0, 0),
    datetime(2000, 2, 29, 12, 30, 45, 123456),
    datetime(2026, 12, 28, 21, 56, 47, 500),
    datetime(9999, 12, 31, 23, 59, 59, 999999),
]
for dt in dts:
    print(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second, dt.microsecond,
          dt.weekday(), dt.isoweekday())

print(dts[0] < dts[1], dts[1] < dts[2], dts[2] == dts[2], dts[5] > dts[4])
print(dates[0] < dates[1], dates[3] == date(2000, 2, 29), dates[7] > dates[6])

print(str(dts[5] - dts[0]))
print(str(dts[0] - dts[5]))
print(str(dts[2] - dts[1]))
print(str(dts[1] - dts[2]))
print(str(dates[7] - dates[0]))

print(str(dts[1] + timedelta(microseconds=1)))
print(str(dts[2] - timedelta(microseconds=1)))
print(str(dts[3] + timedelta(days=1, seconds=43154, microseconds=876544)))
print(str(dates[3] + timedelta(days=365)))
print(str(dates[3] - timedelta(days=365)))

print(str(dts[3].replace(year=2024, month=3, microsecond=0)))
print(str(dates[3].replace(year=2004)))

tds = [
    timedelta(0, 0, 0),
    timedelta(0, 0, -1),
    timedelta(0, -1, 0),
    timedelta(1, 90061, 1500000),
    timedelta(-2, -90061, -1500000),
    timedelta(104248, 0, 1),
    timedelta(104250, 123, 456789),
    timedelta(-104250, 123, 456789),
]
for td in tds:
    print(td.days, td.seconds, td.microseconds, repr(td.total_seconds()))

a = timedelta(2, 50000, 750000)
b = timedelta(-1, 60000, 500000)
print(a < b, a == a, a > b)
print(str(a + b), str(a - b), str(a * 3), str(a * -2), str(-a), str(-b))

bad_dates = [
    (0, 1, 1),
    (10000, 1, 1),
    (2024, 0, 1),
    (2024, 13, 1),
    (2023, 2, 29),
    (1900, 2, 29),
    (2024, 4, 31),
]
for y, m, d in bad_dates:
    try:
        print(str(date(y, m, d)))
    except ValueError as e:
        print("derr", len(str(e)) > 0)

bad_dts = [
    (2024, 1, 1, 24, 0, 0, 0),
    (2024, 1, 1, 0, 60, 0, 0),
    (2024, 1, 1, 0, 0, 60, 0),
    (2024, 1, 1, 0, 0, 0, 1000000),
    (2024, 1, 1, 0, 0, 0, -1),
]
for y, mo, d, h, mi, s, us in bad_dts:
    try:
        print(str(datetime(y, mo, d, h, mi, s, us)))
    except ValueError as e:
        print("dterr", len(str(e)) > 0)

for base_dt, delta in [
    (datetime(9999, 12, 31, 23, 59, 59, 999999), timedelta(microseconds=1)),
    (datetime(1, 1, 1, 0, 0, 0, 0), timedelta(days=-1)),
]:
    try:
        print(str(base_dt + delta))
    except OverflowError as e:
        print("ovf", str(e))

try:
    print(str(date(9999, 12, 31) + timedelta(days=1)))
except OverflowError as e:
    print("ovf", str(e))

try:
    print(str(date(1, 1, 1) - timedelta(days=1)))
except OverflowError as e:
    print("ovf", str(e))
