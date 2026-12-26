# module-level try except-as binding occupies a module global slot (IR type unknown),
# exit release_globals uses pa_rc_dec_unknown. Function-level except-as still binds a local slot.
def g(kind: int) -> int:
    try:
        if kind == 0:
            raise ValueError("zero")
        return kind
    except ValueError as e:
        return len(str(e))


s = 0
try:
    raise ValueError("boom")
except ValueError as e:
    print("caught", str(e))
    s = s + 1
print(s, g(0), g(5))
