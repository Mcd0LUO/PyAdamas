
import redlib
import bluelib
def local(x: int = 33) -> int:
    return x
def run(cb) -> int:
    return cb()
print(run(local), run(redlib.fetch), run(bluelib.fetch))

# --- expect ---
# 33 11 22
