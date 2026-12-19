def widen() -> None:
    c = [0, 0, 0, 0]
    c[1] = 0.5
    print(c[0], c[1], c[2], c[3])

widen()

# --- expect ---
# 0.0 0.5 0.0 0.0
