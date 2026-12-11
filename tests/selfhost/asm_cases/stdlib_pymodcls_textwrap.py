# R48 canonical：模块类 textwrap.TextWrapper —— 构造关键字实参 + fill。
import textwrap

w = textwrap.TextWrapper(width=9)
print(w.fill("one two three four"))
w2 = textwrap.TextWrapper(width=12, initial_indent="  ")
print(w2.fill("aaa bbb ccc"))
