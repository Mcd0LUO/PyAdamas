# R57 T-COV：type(expr) == T / != T 常量折叠（type 值 = const.str 类型名 + mov ; type，
# 比较结果按静态类型名直接折成 const bool）。
x = 5
s = "hi"
f = 2.5
print(type(x) == int, type(x) != str)
print(type(s) == str, type(f) == float)
print(type(x) != int, type(s) == int)
