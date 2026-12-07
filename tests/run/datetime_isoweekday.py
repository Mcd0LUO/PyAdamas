# datetime.isoweekday()（0.952）：周一=1，weekday 是周一=0。
#
# 原来类型检查直接报 `class 'date' has no attribute 'isoweekday'`（pysig 缺方法）。
# 实现：pysig 加方法 + 降级映射到 `DateTimeField(recv, 7)` + 运行期 case 7。
import datetime

# 2024-01-01 是周一
print(datetime.date(2024, 1, 1).weekday(), datetime.date(2024, 1, 1).isoweekday())
# 2024-01-02 周二
print(datetime.date(2024, 1, 2).weekday(), datetime.date(2024, 1, 2).isoweekday())
# 2024-01-07 周日
print(datetime.date(2024, 1, 7).weekday(), datetime.date(2024, 1, 7).isoweekday())

# datetime 同样支持
t = datetime.datetime(2024, 3, 15, 12, 30, 45)
print(t.weekday(), t.isoweekday())

# --- expect ---
# 0 1
# 1 2
# 6 7
# 4 5
