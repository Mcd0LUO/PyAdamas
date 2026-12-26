
import redtest
import bluetest
def run(flag: bool) -> int:
    cb = redtest.fetch
    if flag:
        cb = bluetest.fetch
    copy = cb
    return copy()
print(run(True), run(False))

# --- expect ---
# 22 11
