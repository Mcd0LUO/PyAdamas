# statistics.mode/multimode use linear counting with first-occurrence tie order.
import statistics

print(statistics.mode([1, 1, 2, 3, 3, 3, 3, 4]))
print(statistics.mode([3, 1, 3, 2, 3]))
print(statistics.mode([1, 2, 2, 1]))
print(statistics.mode([7]))
print(statistics.multimode([1, 1, 2, 2, 3, 3, 3]))
print(statistics.multimode([3, 3, 1, 1, 2]))
print(statistics.multimode([1, 2, 3]))
print(statistics.multimode([]))
print(statistics.mode([0, 0, 1]))

# --- expect ---
# 3
# 3
# 1
# 7
# [3]
# [3, 1]
# [1, 2, 3]
# []
# 0
