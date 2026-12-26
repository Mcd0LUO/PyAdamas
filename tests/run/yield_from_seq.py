# yield from supports range / bytes / list (previously range and bytes errored directly)

def g():
    yield from range(3)
    yield from b"ab"
    yield from [7, 8]
    yield from (9,)

print(list(g()))

# --- expect ---
# [0, 1, 2, 97, 98, 7, 8, 9]
