
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch as cb
    else:
        from bluetest import fetch as cb
    other = cb
    return other()
print(run(False), run(True))

# --- expect ---
# 22 11
