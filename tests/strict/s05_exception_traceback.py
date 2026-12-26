# expect: unsupported: exception attribute .__traceback__
# Exception __traceback__/__context__ are real CPython attributes, not implemented here.
# Lowering used to pass the exception pointer through (printing 99498760223040),
# a silent wrong value; now rejected at build time as "not implemented", not "no such attr".
def f() -> None:
    try:
        raise ValueError("boom")
    except ValueError as e:
        print(e.__traceback__)


f()
