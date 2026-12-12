# R57 T-COV：内建 isinstance 的静态常量折叠（stage0 -O0 不求值实参，直接 const bool）。
x = 5
s = "hi"
xs = [1, 2]
d = {"a": 1}
bx = bytes([1])
print(isinstance(x, int), isinstance(x, str), isinstance(s, str))
print(isinstance(xs, list), isinstance(d, dict), isinstance(True, int))
print(isinstance(x, bool), isinstance(2.5, float), isinstance(bx, bytes))
