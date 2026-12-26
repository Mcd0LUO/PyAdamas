# datetime.timedelta construction normalization (days/seconds/micros args) and fields.
from datetime import timedelta

a = timedelta(days=2, hours=3)
print(a.days, a.seconds, a.microseconds)
print(a.total_seconds())
b = timedelta(seconds=-1)
print(b.days, b.seconds)
c = timedelta(weeks=1, days=1, milliseconds=5)
print(c.days, c.seconds, c.microseconds)
e = timedelta()
print(e.days, e.seconds, e.microseconds)
