
import redtest as lib
class Box:
    def __init__(self) -> None:
        self.value = 1
def run() -> int:
    lib = Box()
    lib.value = 9
    return lib.value
print(run(), lib.value)

# --- expect ---
# 9 100
