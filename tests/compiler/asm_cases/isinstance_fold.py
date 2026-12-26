# builtin isinstance static constant folding (stage0 -O0 does not evaluate arg, emits const bool).
x = 5
s = "hi"
xs = [1, 2]
d = {"a": 1}
bx = bytes([1])
print(isinstance(x, int), isinstance(x, str), isinstance(s, str))
print(isinstance(xs, list), isinstance(d, dict), isinstance(True, int))
print(isinstance(x, bool), isinstance(2.5, float), isinstance(bx, bytes))
