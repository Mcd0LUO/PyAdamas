
def run(flag: bool) -> int:
    if flag:
        from redtest import fetch
    return fetch()
try:
    print(run(False))
except UnboundLocalError:
    print("unbound")

# --- expect ---
# unbound
