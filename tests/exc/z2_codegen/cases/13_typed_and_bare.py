# Z3: typed catch mixed with bare except; verifies the dispatch chain stops testing after a
# bare except (later handlers become dead code, matching the old path).
def f(n: int) -> str:
    r: str = "none"
    try:
        if n == 1:
            raise ValueError("v")
        if n == 2:
            raise KeyError("k")
        r = "ok"
    except ValueError:
        r = "VE"
    except:
        r = "BARE"
    return r


print(f(1))
print(f(2))
print(f(3))

# --- expect ---
# VE
# BARE
# ok
