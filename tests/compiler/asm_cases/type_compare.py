# type(expr) == T / != T constant folding (type value = const.str type name + mov ; type,
# comparison result folded directly to const bool by static type name).
x = 5
s = "hi"
f = 2.5
print(type(x) == int, type(x) != str)
print(type(s) == str, type(f) == float)
print(type(x) != int, type(s) == int)
