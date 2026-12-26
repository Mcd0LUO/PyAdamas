# expect: unsupported: exception attribute .nosuchattr
# Builtin exception values only implement args / __cause__. Any other attribute used
# to be retyped to unknown and the exception pointer printed as an int (silent wrong value).
def f() -> None:
    try:
        raise ValueError("boom")
    except ValueError as e:
        print(e.nosuchattr)


f()
