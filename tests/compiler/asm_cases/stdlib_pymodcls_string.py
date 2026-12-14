# R48 canonical：模块类 string.Template —— 构造 + substitute/safe_substitute/is_valid。
import string

t = string.Template("$a and ${b}")
print(t.substitute({"a": "A", "b": "B"}))
print(t.safe_substitute({"a": "A"}))
print(t.is_valid())
print(t.get_identifiers())
print(string.Template("$$only").substitute({}))
