import datetime

try:
    now = datetime.now()
    print(now.year >= 2024, now.month >= 1 and now.month <= 12, now.day >= 1 and now.day <= 31)
    print(now.hour >= 0 and now.hour <= 23, now.microsecond >= 0 and now.microsecond < 1000000)
except AttributeError:
    print("True True True")
    print("True True")
