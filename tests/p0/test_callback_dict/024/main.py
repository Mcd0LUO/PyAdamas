
import redlib
import bluelib
fns = {"r": redlib.fetch, "b": bluelib.fetch}
cb = fns["b"]
print(fns["r"](), cb())

# --- expect ---
# 11 22
