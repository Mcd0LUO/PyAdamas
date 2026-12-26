# pyadamas: vt-isolate
# Compile time only checks static types, unknown args slip through; runtime spawn rechecks closure captures,
# heap args (not channel / not vthread handle) raise RuntimeError.
def worker(x) -> None:
    print("worker ran")


def spawn_it(y) -> None:
    h = go worker(y)
    join(h)


values = [1, 2, 3]
try:
    spawn_it(values)
except RuntimeError:
    print("rejected")

ok = spawn_it(7) if False else None
try:
    spawn_it(7)
except RuntimeError:
    print("should not happen")
print("done")

# --- expect ---
# rejected
# worker ran
# done
