# expect: takes no arguments (no __init__)
# Instantiating a class without __init__ with args: CPython raises TypeError.
# Used to be allowed for a bogus reason (SafeUUID is actually an Enum), dropping args silently.
class Empty:
    pass

a = Empty(1, 2, "bug")
