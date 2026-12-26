
import redlib
import bluelib
fns = [redlib.fetch, bluelib.fetch]
print(fns[0](), fns[1]())

# --- expect ---
# 11 22
