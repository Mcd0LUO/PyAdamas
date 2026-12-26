# == / != type pairs: str/bytes on the left and non-strings on the right used to segfault (codegen dereferenced
# the left operand as a string based on its static type, reading len at +8); Optional[str] compared with str
# crashed too. Pins here: constant False/True, optional strings compared by content,
# existing same-type and bytes/str rules unaffected.

def str_vs_int() -> bool:
    return "a" == 1

def int_vs_str() -> bool:
    return 1 == "a"

def str_ne_int() -> bool:
    return "a" != 1

def str_vs_none() -> bool:
    return "a" == None

def str_vs_true() -> bool:
    return "a" == True

def bytes_vs_int() -> bool:
    return b"a" == 1

def str_vs_float() -> bool:
    return "a" == 1.5

def opt_left(s: str | None) -> bool:
    return "a" == s

def opt_right(s: str | None) -> bool:
    return s == "a"

print(str_vs_int(), int_vs_str(), str_ne_int())
print(str_vs_none(), str_vs_true(), bytes_vs_int(), str_vs_float())
print(opt_left(None), opt_left("a"), opt_right(None), opt_right("a"))
print("a" == "a", "a" != "b", "a" == "b")
# Aligned with CPython: **str and bytes are never equal**.
# Previously expected True here -- that was the bug: `str_like` classified Str/Bytes as one class,
# both sides matched and fell to `pa_str_eq` comparing by content. Both static types are known, so emit a constant directly.
print(b"a" == "a", b"a" != "a")
# --- expect ---
# False False True
# False False False False
# False True False True
# True True False
# False True
