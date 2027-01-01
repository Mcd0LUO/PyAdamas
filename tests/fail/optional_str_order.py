# expect: unsupported: comparison str with str | None/str
def f(s: str | None) -> bool:
    return s < "a"