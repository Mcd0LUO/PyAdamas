
def run(flag: bool) -> int:
    if flag:
        import redtest as lib
    return lib.fetch()
try:
    print(run(False))
except UnboundLocalError:
    print("unbound")

# --- expect ---
# unbound
