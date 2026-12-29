import datetime


def main() -> None:
    dt = datetime.datetime(2024, 2, 29, 13, 45, 59, 123456)
    print(dt.isoformat(), str(dt))
    print(dt.strftime("%Y-%m-%d %H:%M:%S.%f %% %z %Z %a"))
    d = datetime.date(2024, 1, 1)
    print(d.isoformat(), str(d))
    td1 = datetime.timedelta(days=2, seconds=3661, microseconds=500000)
    td2 = datetime.timedelta(days=1, seconds=10)
    print(str(td1), td1.days, td1.seconds, td1.microseconds)
    print(str(td1 // 2), str(td1 / 2), td1 // td2, round(td1 / td2, 4))


main()
