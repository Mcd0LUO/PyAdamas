
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch
    else:
        from bluetest import fetch
    return fetch()
print(run(True), run(False))

# --- expect ---
# 11 22
