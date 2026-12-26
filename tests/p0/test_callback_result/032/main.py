
import redlib
import bluelib
def select(flag: bool):
    if flag:
        return redlib.fetch
    return bluelib.fetch
f = select(True)
print(f(), select(False)())

# --- expect ---
# 11 22
