import os
def f() -> None:
    d = os.environ
    d["K"] = "1"
f()
