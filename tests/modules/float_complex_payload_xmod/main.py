from lib import DEFAULT_VAL, fd, scaled
print(DEFAULT_VAL)
print(fd())
print(scaled(1.0000001))
print(fd(1.234567891234567))
# --- expect ---
# 1.0000001
# 1.0000001
# 3.0000001000000003
# 1.234567891234567
