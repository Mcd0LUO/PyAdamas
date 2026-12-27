# 0.613: go argument binding matches ordinary calls (defaults / keywords / *args)
# join each result so output order is deterministic (concurrent order varies; tests must compare).

def worker(x: int, retry: int = 3) -> None:
    print("worker", x, retry)

def many(*args) -> None:
    print("many", len(args))

join(go worker(1))
join(go worker(x=5, retry=7))
join(go many(1, 2, 3))

# --- expect ---
# worker 1 3
# worker 5 7
# many 3
