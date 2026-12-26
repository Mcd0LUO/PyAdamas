
import redfn as lib
from redfn import fetch
def blue() -> int:
    import bluefn as lib
    return lib.fetch()
def red() -> int:
    return lib.fetch()
def local() -> int:
    from bluefn import fetch
    return fetch()
def unused() -> int:
    import bluefn as lib
    return lib.fetch()
class Box:
    def __init__(self) -> None:
        self.value = 1
def set_value(lib: Box) -> None:
    lib.value = 9
box = Box()
set_value(box)
print(box.value, lib.value)
print(red(), blue(), lib.fetch())
print(blue(), red(), lib.fetch())
print(fetch(), local(), fetch())

# --- expect ---
# 9 100
# 11 22 11
# 22 11 11
# 11 22 11
