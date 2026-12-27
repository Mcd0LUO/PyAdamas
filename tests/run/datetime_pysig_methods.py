# datetime native class method table comparison (same-shape CPython 3.14 script)
# date.toordinal() is unsupported in PA (pre-existing gap, see historical stdlib gap record), out of scope here.
from datetime import date, datetime, timedelta

d = date(2024, 2, 29)
print("d", d.isoformat(), d.weekday())
print("dfmt", d.strftime("%Y-%m-%d"))

dt = datetime(2024, 1, 1, 12, 30, 45)
print("dt", dt.isoformat())
print("dtfmt", dt.strftime("%Y/%m/%d %H:%M:%S"))
print("dtweek", dt.weekday())

td = timedelta(days=1, seconds=3600)
print("td", td.total_seconds())
print("tddays", td.days, td.seconds)

# --- expect ---
# d 2024-02-29 3
# dfmt 2024-02-29
# dt 2024-01-01T12:30:45
# dtfmt 2024/01/01 12:30:45
# dtweek 0
# td 90000.0
# tddays 1 3600
