# try body completes normally (no exception): the new path must not change behavior on the normal path.
def count(n: int) -> int:
    total: int = n
    try:
        total = total + 1
        total = total * 2
    except Exception:
        total = -1
    return total

print(count(20))
print(count(0))

# --- expect ---
# 42
# 2
