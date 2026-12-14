def f() -> int:
    s: str = ""
    t: str = ""
    try:
        raise ValueError("bad value")
    except ValueError as e:
        s = str(e)
        print(s)
        t = "x: " + str(e)
        print(t)
    return 0

f()
