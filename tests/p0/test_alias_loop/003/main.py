
def run() -> None:
    for i in range(4):
        if i % 2 == 0:
            import redtest as lib
        else:
            import bluetest as lib
        print(lib.fetch())
run()

# --- expect ---
# 11
# 22
# 11
# 22
