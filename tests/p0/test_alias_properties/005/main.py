
import redtest as red
import bluetest as blue
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    else:
        import bluetest as lib
    lib.value = lib.value + 1
    return lib.value
print(run(True), run(False), red.value, blue.value)

# --- expect ---
# 12 23 12 23
