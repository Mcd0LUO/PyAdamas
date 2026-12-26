# canonical: module class textwrap.TextWrapper -- keyword constructor args + fill.
import textwrap

w = textwrap.TextWrapper(width=9)
print(w.fill("one two three four"))
w2 = textwrap.TextWrapper(width=12, initial_indent="  ")
print(w2.fill("aaa bbb ccc"))
