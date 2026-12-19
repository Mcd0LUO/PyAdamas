# min/max(key=len)（0.954）：键表由编译器物化，运行期线性扫描。
print(min(["bb", "a", "ccc"], key=len))
print(max(["bb", "a", "ccc"], key=len))
print(min([], key=len) if False else min(["zz", "y"], key=len))

# --- expect ---
# a
# ccc
# y
