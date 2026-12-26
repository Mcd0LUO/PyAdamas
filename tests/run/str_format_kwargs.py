# str.format() keyword fields: {name}, positional+keyword mix, format specifiers.
print("{x}".format(x=9))
print("{a}-{b}".format(a=1, b=2))
print("{0}-{x}".format(7, x=8))
print("{x:>5}".format(x="ab"))
print("{x}{x}".format(x=3))
print("{}".format(1.5))
print("{x:.2f}".format(x=3.14159))

# --- expect ---
# 9
# 1-2
# 7-8
#    ab
# 33
# 1.5
# 3.14
