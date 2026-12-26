# time.strptime field widths/ranges/derived fields/trailing text, and datetime.strftime %f (whole seconds).
# Only parses/formats by format string, independent of local timezone, comparable with CPython byte-for-byte.
import datetime
import time

# Compact date: %Y reads only 4 digits, %m/%d 2 digits each (Win64 previously took whole digit string as year),
# and derived fields: wday Monday=0, yday 1-based, isdst=-1 without %Z/%z.
cases: list[tuple[str, str]] = [
    ("20240229", "%Y%m%d"),
    ("20200101", "%Y%m%d"),
    ("2024-02-29", "%Y-%m-%d"),
    ("2000-02-29", "%Y-%m-%d"),
    ("2024-12-31", "%Y-%m-%d"),
    ("1970-01-01", "%Y-%m-%d"),
    ("2020-01", "%Y-%m"),
    ("07:09", "%H:%M"),
]
for s, fmt in cases:
    t = time.strptime(s, fmt)
    print(t[0], t[1], t[2], t[3], t[4], t[5], t[6], t[7], t[8])

# Trailing text must be fully consumed by format string (CPython reports unconverted data remains).
bad: list[tuple[str, str]] = [
    ("2020-01-01x", "%Y-%m-%d"),
    ("12345", "%Y"),
    ("2020-01-01 00:60", "%Y-%m-%d %H:%M"),
]
for s, fmt in bad:
    try:
        time.strptime(s, fmt)
        print("no error", s)
    except ValueError as e:
        print("err", str(e))

# Ranges: text for format/date validation failures matches CPython.
bad2: list[tuple[str, str]] = [
    ("2020-13-01", "%Y-%m-%d"),
    ("2020-01-00", "%Y-%m-%d"),
    ("2024-02-30", "%Y-%m-%d"),
    ("2020-04-31", "%Y-%m-%d"),
    ("2100-02-29", "%Y-%m-%d"),
    ("2020-01-01 24:00", "%Y-%m-%d %H:%M"),
]
for s, fmt in bad2:
    try:
        time.strptime(s, fmt)
        print("no error", s)
    except ValueError as e:
        print("err", str(e))

# datetime.strftime %f: whole seconds only, fixed 000000; %%f stays literal %f.
dt = datetime.datetime(2024, 1, 2, 12, 34, 56)
d = datetime.date(2024, 1, 2)
fmts: list[str] = ["%H:%M:%S.%f", "%f", "%%f", "%Y%m%d%f"]
for fmt in fmts:
    print(dt.strftime(fmt), d.strftime(fmt))

# --- expect ---
# 2024 2 29 0 0 0 3 60 -1
# 2020 1 1 0 0 0 2 1 -1
# 2024 2 29 0 0 0 3 60 -1
# 2000 2 29 0 0 0 1 60 -1
# 2024 12 31 0 0 0 1 366 -1
# 1970 1 1 0 0 0 3 1 -1
# 2020 1 1 0 0 0 2 1 -1
# 1900 1 1 7 9 0 0 1 -1
# err unconverted data remains: x
# err unconverted data remains: 5
# err unconverted data remains: 0
# err time data '2020-13-01' does not match format '%Y-%m-%d'
# err time data '2020-01-00' does not match format '%Y-%m-%d'
# err day 30 must be in range 1..29 for month 2 in year 2024
# err day 31 must be in range 1..30 for month 4 in year 2020
# err day 29 must be in range 1..28 for month 2 in year 2100
# err time data '2020-01-01 24:00' does not match format '%Y-%m-%d %H:%M'
# 12:34:56.000000 00:00:00.000000
# 000000 000000
# %f %f
# 20240102000000 20240102000000
