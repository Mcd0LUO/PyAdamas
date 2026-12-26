
import kwmod
items = [1, 2, 3]
h = go kwmod.receive(seq=items)
items = [4, 5, 6]
join(h)
print(items)

# --- expect ---
# [1, 2, 3]
# [4, 5, 6]
