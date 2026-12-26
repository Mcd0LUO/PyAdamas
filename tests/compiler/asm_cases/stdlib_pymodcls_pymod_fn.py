# canonical: module classes mixed with module functions (extern global order + import.module dedup).
import textwrap
import string

print(textwrap.fill("a b c", 3))
t = string.Template("$x")
print(t.substitute({"x": "y"}))
print(string.capwords("p q"))
