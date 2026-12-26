
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    a = lib.fetch
    b = a
    c = b
    return c()
print(run(False), run(True))

# --- expect ---
# 22 11
