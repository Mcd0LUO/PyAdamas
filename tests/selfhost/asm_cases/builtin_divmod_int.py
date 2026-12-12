# R57 T-COV：内建 divmod(int, int) —— bin.floordiv + bin.mod + tuple.new（无 rt 调用）。
print(divmod(7, 3))
print(divmod(-7, 3))
print(divmod(7, -3))
print(divmod(-7, -3))
print(divmod(0, 5))
