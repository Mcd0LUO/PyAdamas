# Z3: multi-handler dispatch chain. The exception is tested with lower_exc_match handler by
# handler in order; if none matches, pa_eh_rethrow restarts phase 1 (equivalent to old ExcReraise).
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
    except KeyError:
        r = "KE"
    except Exception:
        r = "EX"
    return r


print(f(1))
print(f(2))
print(f(3))

# --- expect ---
# VE
# KE
# ok
