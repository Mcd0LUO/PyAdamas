# Keyed nlargest/nsmallest preserve CPython's stable tie order.
import heapq

vals = [3, 1, 3, 2, 1]
print(heapq.nlargest(3, vals, key=lambda x: x))
print(heapq.nsmallest(3, vals, key=lambda x: x))
big = list(range(400))
print(heapq.nlargest(8, big, key=lambda x: x % 17))
print(heapq.nsmallest(8, big, key=lambda x: x % 17))

# --- expect ---
# [3, 3, 2]
# [1, 1, 2]
# [16, 33, 50, 67, 84, 101, 118, 135]
# [0, 17, 34, 51, 68, 85, 102, 119]
