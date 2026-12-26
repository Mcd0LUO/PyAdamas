
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    return lib.fetch()
print(run(True), run(False))

# --- expect ---
# 11 22
