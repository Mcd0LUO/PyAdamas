# R57 T-COV B04：datetime.timedelta 构造归一化（days/seconds/micros 三实参）与字段。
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
