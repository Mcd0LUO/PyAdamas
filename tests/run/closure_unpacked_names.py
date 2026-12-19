def pair(x: object):
    def cap() -> object:
        return x
    def dflt(y: object = x) -> object:
        return y
    return cap, dflt

cap, dflt = pair(None)
print(cap() is None, dflt() is None)
cap, dflt = pair("kept")
print(cap(), dflt(), dflt("override"))

# --- expect ---
# True True
# kept kept override
