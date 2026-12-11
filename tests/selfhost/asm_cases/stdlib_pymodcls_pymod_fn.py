# R48 canonical：模块类与模块函数混用（extern 全局顺序 + import.module 去重）。
import textwrap
import string

print(textwrap.fill("a b c", 3))
t = string.Template("$x")
print(t.substitute({"x": "y"}))
print(string.capwords("p q"))
