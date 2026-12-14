# R60 cov-eq：str/bytes 的 % 格式化（stage0 lower_percent_format）
print("%d" % 42)
print("%5d|%-5d|%05d|%+d" % (42, 42, 42, 7))
print("%f|%.2f|%08.2f|%e" % (1.5, 1.5, 3.14159, 1234.5))
print("%x|%X|%o" % (255, 255, 8))
print("%s|%10s|%-10s" % ("hi", "hi", "hi"))
print("%d+%d=%d" % (1, 2, 3))
print("%s=%d" % ("a", 5))
print("%r" % "hi")
print("%f" % 2)
print("%d" % True)
print("%s" % None)
xs = [1, "a"]
v = xs[0]
print("%s" % v)
print("%s" % ("a" + "b"))
y = b"%d" % 3
print(y)
