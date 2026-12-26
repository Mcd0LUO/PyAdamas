# Minimal closed loop: direct raise in the function body, single catch-all
# (except Exception), continue / return only after try. New path applies only to this shape.
def classify(n: int) -> str:
    r: str = "none"
    try:
        if n == 1:
            raise ValueError("boom")
        if n == 2:
            raise KeyError("k")
        r = "ok"
    except Exception as e:
        r = "caught:" + e
    return r

print(classify(1))
print(classify(2))
print(classify(3))

# --- expect ---
# caught:boom
# caught:k
# ok
