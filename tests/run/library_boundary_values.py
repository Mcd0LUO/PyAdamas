import bisect
import calendar
import heapq
import statistics


def record(x: int) -> int:
    print("key", x)
    return x // 10


print(statistics.pstdev([1e-200, -1e-200]) / 1e-200 > 0.99)
print(int(statistics.stdev([1e200, -1e200]) / 1e200 * 1000.0))
print(statistics.mean([1e308, 1e308]) == 1e308)
print(statistics.mean([1e308, 1e308, -1e308, -1e308]))
print(statistics.stdev([1e308, 1e308]))
print(statistics.pstdev([0.0, 0.0]))
for m in [0, 13]:
    try:
        print(calendar.timegm((2024, m, 1, 0, 0, 0)))
    except ValueError:
        print("bad month", m)
print(calendar.timegm((2024, 1, 32, 0, 0, 0)))
try:
    print(bisect.bisect_left([1, 3], 9, 0, 4))
except IndexError:
    print("left index")
try:
    print(bisect.bisect_right([1, 3], 9, 0, 4))
except IndexError:
    print("right index")
print(bisect.bisect_left([1, 3], 1, 0, 3))
print(list(heapq.merge([1, 2, 3], [10, 11], key=record)))
print(list(heapq.merge([23, 15], [24, 16], key=record, reverse=True)))

# --- expect ---
# True
# 1414
# True
# 0.0
# 0.0
# 0.0
# bad month 0
# bad month 13
# 1706745600
# left index
# right index
# 0
# key 1
# key 10
# key 2
# key 3
# [1, 2, 3, 10, 11]
# key 23
# key 24
# key 15
# key 16
# [23, 24, 15, 16]
