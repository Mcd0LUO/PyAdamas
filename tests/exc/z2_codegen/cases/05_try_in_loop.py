# try inside a loop: each try entry takes a temp stack watermark (RcMark), each normal exit
# cleans up once (RcCleanup); the exception path is cleaned by the landing pad. Both repeat.
def loop(n: int) -> int:
    i: int = 0
    hits: int = 0
    while i < n:
        try:
            if i % 2 == 1:
                raise ValueError("odd")
            print("even", i)
        except Exception:
            hits = hits + 1
        i = i + 1
    return hits

print(loop(5))

# --- expect ---
# even 0
# even 2
# even 4
# 2
