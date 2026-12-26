# str literal / print / + / += / len
s: str = "ab"
print(s)
print(len(s))
t: str = s + "cd"
print(t)
print(len(t))
s += "ef"
print(s)
print(len(s))
e: str = ""
print(len(e))
e += "x"
print(e)
print(len(e))
print("hello" + " " + "world")
print("a\tb")
print("中文 utf8 ✓")
print("q: \"x\"")
u: str = s
u += t
print(u)
print(len(u))
