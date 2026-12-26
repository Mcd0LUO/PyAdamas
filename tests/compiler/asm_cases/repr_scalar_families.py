# repr scalar families (int/bool/float/str) and big (pa_big_str).
a: big = -123456789012345678901234567890
print(repr(a), str(a))
print(repr(5), repr(True))
f: float = 2.5
print(repr(f), repr("ab"))
