# R57 T-COV B04：datetime 原生类（date/datetime 构造 + 方法 + 字段）canonical 用例。
import datetime

d = datetime.date(2024, 2, 29)
print(d.isoformat(), d.year, d.month, d.day)
print(d.weekday(), d.isoweekday())
print(d.strftime("%Y-%m-%d"))
t = datetime.datetime(2024, 1, 2, 3, 4, 5)
print(t.isoformat())
print(t.hour, t.minute, t.second)
print(t.strftime("%H:%M:%S"), t.weekday())
u = datetime.datetime(2024, 1, 2)
print(u.isoformat())
