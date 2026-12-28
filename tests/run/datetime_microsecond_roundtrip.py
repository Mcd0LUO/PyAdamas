from datetime import date, datetime, timedelta

base = datetime(2020, 1, 1)
tick = timedelta(microseconds=1)
after = base + tick
before = base - tick
print(after, (after - base).microseconds, after.microsecond)
print(before, before.isoformat(), before.strftime("%S.%f %%f"))
print(after > base, before < base, before == after, after != base)
print((base - after).days, (base - after).seconds, (base - after).microseconds)
print(before + tick == base, after - tick == base)
leap = datetime(2024, 2, 29, 23, 59, 59, 999999)
print(leap + tick, leap + tick - leap)
epoch = datetime(1970, 1, 1, microsecond=5)
print(epoch - timedelta(microseconds=6))
print(epoch.isoformat(), epoch.strftime("%f"), str(epoch))
print(datetime(2020, 2, 3, 4), datetime(2020, 2, 3, 4, 5))
print(date(2024, 2, 29) + timedelta(seconds=86399, microseconds=999999))
print(datetime(9999, 12, 31, 23, 59, 59, 999999) - datetime(1, 1, 1))

print((before - base).total_seconds() == -0.000001)
print((after - base).total_seconds() == 0.000001)
print((leap - (leap + tick)).total_seconds() == -0.000001)

# --- expect ---
# 2020-01-01 00:00:00.000001 1 1
# 2019-12-31 23:59:59.999999 2019-12-31T23:59:59.999999 59.999999 %f
# True True False True
# -1 86399 999999
# True True
# 2024-03-01 00:00:00 0:00:00.000001
# 1969-12-31 23:59:59.999999
# 1970-01-01T00:00:00.000005 000005 1970-01-01 00:00:00.000005
# 2020-02-03 04:00:00 2020-02-03 04:05:00
# 2024-02-29
# 3652058 days, 23:59:59.999999
# True
# True
# True
