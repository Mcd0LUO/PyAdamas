# datetime.isoweekday(): Monday=1, weekday is Monday=0.
#
# Previously typecheck reported `class 'date' has no attribute 'isoweekday'` (missing in pysig).
# Implementation: add pysig method + lower to `DateTimeField(recv, 7)` + runtime case 7.
import datetime

# 2024-01-01 is Monday
print(datetime.date(2024, 1, 1).weekday(), datetime.date(2024, 1, 1).isoweekday())
# 2024-01-02 Tuesday
print(datetime.date(2024, 1, 2).weekday(), datetime.date(2024, 1, 2).isoweekday())
# 2024-01-07 Sunday
print(datetime.date(2024, 1, 7).weekday(), datetime.date(2024, 1, 7).isoweekday())

# datetime also supports it
t = datetime.datetime(2024, 3, 15, 12, 30, 45)
print(t.weekday(), t.isoweekday())

# --- expect ---
# 0 1
# 1 2
# 6 7
# 4 5
