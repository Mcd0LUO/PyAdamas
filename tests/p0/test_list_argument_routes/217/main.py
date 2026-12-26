from relaylib import change
a: list[float] = [1.5]
change(a)
print(a)

# --- expect ---
# [2.5, 3.0]
