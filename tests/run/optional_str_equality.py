# Optional[str] / Optional[bytes] == and != must be NULL-safe in both value and branch contexts.
def eq_str(a: str | None, b: str | None) -> bool:
    return a == b


def ne_str(a: str | None, b: str | None) -> bool:
    return a != b


def eq_str_br(a: str | None, b: str | None) -> bool:
    if a == b:
        return True
    return False


def eq_bytes(a: bytes | None, b: bytes | None) -> bool:
    return a == b


def ne_bytes(a: bytes | None, b: bytes | None) -> bool:
    return a != b


print(eq_str(None, "a"), eq_str("a", None), eq_str(None, None), eq_str("ab", "ab"), eq_str("a", "b"))
print(ne_str(None, "a"), ne_str("a", None), ne_str(None, None), ne_str("ab", "ab"), ne_str("a", "b"))
print(eq_str_br(None, "a"), eq_str_br("a", None), eq_str_br(None, None), eq_str_br("x", "x"))
print(eq_bytes(None, b"a"), eq_bytes(b"a", None), eq_bytes(None, None), eq_bytes(b"a", b"a"), eq_bytes(b"a", b"b"))
print(ne_bytes(None, b"a"), ne_bytes(None, None), ne_bytes(b"a", b"b"))

# --- expect ---
# False False True True False
# True True False False True
# False False True True
# False False True True False
# True False True
