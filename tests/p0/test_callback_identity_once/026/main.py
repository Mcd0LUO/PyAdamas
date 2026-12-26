
import redlib
import bluelib
calls = 0
def pick(flag: bool):
    global calls
    calls += 1
    if flag:
        return redlib.fetch
    return bluelib.fetch
print(pick(False)(), calls, pick(True)(), calls)

# --- expect ---
# 22 1 11 2
