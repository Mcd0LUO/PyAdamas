
import boxes
def side() -> int:
    print("side")
    return 1
print(boxes.Box().value)
print(isinstance(side(), int))

# --- expect ---
# init
# 42
# side
# True
