
import eastside as left
import westside as right
a = left.Box(7)
b = right.Box("ok")
print(a.value(), b.value(), a.n, b.s)

# --- expect ---
# 8 ok! 7 ok
