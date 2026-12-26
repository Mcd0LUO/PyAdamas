# New-to-new: the inner catch-all (except Exception) does not catch SystemExit; landing
# dispatch mismatches -> pa_eh_rethrow re-unwinds, the outer catch-all catches it.
# Also verifies cross-function table-driven unwinding (inner frame freed by personality batch cleanup).
def inner() -> None:
    try:
        raise SystemExit("bye")
    except Exception:
        print("inner should not print")

def outer() -> None:
    try:
        inner()
    except:
        print("outer caught")

outer()

# --- expect ---
# outer caught
