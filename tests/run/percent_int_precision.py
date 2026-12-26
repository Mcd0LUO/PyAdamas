# Precision of % integer conversions (CPython: minimum digits, left zero-pad; sign and 0 flag interaction)
print("%.3d" % 5)
print("%5.3d" % 5)
print("%-5.3d" % 5)
print("%05.3d" % 5)
print("%+.3d" % 5)
print("% .3d" % 5)
print("%.5d" % -42)
print("%08.5d" % -42)
print("%8.5d" % -42)
print("%-8.5d" % -42)
print("%08.3d" % 7)
print("%8.3d" % 7)
print("%.0d" % 0)
print("%.0d" % 42)
print("%.2d" % 0)
print("%.3x" % 255)
print("%8.4x" % 255)
print("%08.4x" % 255)
print("%.4X" % 255)
print("%.4o" % 8)
print("%+.4x" % 255)
print("%-8.4x" % 255)
print("%.5d" % 1234567)
print("%06.2d" % -3)

# Paths without precision are unchanged (0 flag / width / sign)
print("%05d" % 42)
print("%+5d" % 42)
print("% 5d" % 42)
print("%-5d|" % 42)
print("%x %X %o" % (255, 255, 8))

# format()/f-string integer specifiers with precision raise ValueError (same as CPython)
try:
    v = 5
    t = f"{v:.3d}"
    print(t)
except ValueError:
    print("fmt err")
# --- expect ---
# 005
#   005
# 005  
# 00005
# +005
#  005
# -00042
# -0000042
#   -00042
# -00042  
# 00000007
#      007
# 0
# 42
# 00
# 0ff
#     00ff
# 000000ff
# 00FF
# 0010
# +00ff
# 00ff    
# 1234567
# -00003
# 00042
#   +42
#    42
# 42   |
# ff FF 10
# fmt err
