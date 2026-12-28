# CPython oracle for P1-1b extra str methods.
print("42".zfill(5), "-42".zfill(5), "+42".zfill(5), "abc".zfill(2))
print("hi".ljust(6), "hi".ljust(6, "*"), "hi".rjust(6, "."), "hi".center(5, "-"), "hi".center(6, "-"))
print("a".center(4, "\u00b7"))
print("foobar".removeprefix("foo"), "foobar".removeprefix("baz"))
print("foobar".removesuffix("bar"), "foobar".removesuffix("baz"))
print("a\nb\r\nc\rd".splitlines())
print("a\nb\r\nc\rd".splitlines(True))
print("a\u0085b\u2028c\u2029d\ve\ff".splitlines())
print("a\tb\t\tc".expandtabs(4), "12\t3\n4\t5".expandtabs(4), "a\tb".expandtabs(-1))
print("a,b,c,d".rsplit(",", 2), "a,b,c".rsplit(","))
print("  one   two\tthree\nfour  ".rsplit())
print("  one   two   three  ".rsplit(None, 1))
print("foobar".startswith(("baz", "foo")), "foobar".startswith(("x", "y")))
print("foobar".endswith(("x", "bar")), "foobar".endswith(("x", "y")))

try:
    print("ab".ljust(5, "xy"))
except TypeError as e:
    print("jerr", len(str(e)) > 0)
try:
    print("a,b".rsplit(""))
except ValueError as e:
    print("rerr", str(e))
