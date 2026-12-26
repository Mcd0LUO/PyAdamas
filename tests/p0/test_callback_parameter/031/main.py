
import redlib
import bluelib
def invoke(cb) -> int:
    return cb()
print(invoke(redlib.fetch), invoke(bluelib.fetch))

# --- expect ---
# 11 22
