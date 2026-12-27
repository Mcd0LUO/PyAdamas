# Zeroing an old global generator re-enters finally and overwrites the newly published value.
# The next read in the same block must reload the global, never forward the replaced and freed value to next.
def stream(n: int):
    try:
        yield n
        yield n * 10
    finally:
        if n == 1:
            install(3)

current = stream(1)

def install(n: int) -> None:
    global current
    current = stream(n)

def replace_and_read() -> int:
    global current
    current = stream(2)
    return next(current)

print(next(current))
print(replace_and_read())
print(next(current))

# --- expect ---
# 1
# 3
# 30
