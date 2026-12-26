# Worker inner try has no matching except (nested try/except/finally): zero-cost unwind must
# cross the trampoline into the catch-all LP, exception stored in handle and rethrown by join; finally runs normally,
# process must not exit as uncaught.
# contract: docs/design/vthread.md:85-88 -- escaping exception saved to handle, rethrown by join.
def leaf(msg: str):
    raise ValueError(msg)


def worker():
    try:
        try:
            leaf("boom")
        except KeyError:
            print("inner mismatch")
        finally:
            print("cleanup")
    except LookupError:
        print("outer mismatch")


def plain():
    try:
        raise ValueError("plain")
    finally:
        print("plain cleanup")


h = go worker()
try:
    join(h)
except ValueError as e:
    print("caught", str(e))
h2 = go plain()
try:
    join(h2)
except ValueError as e:
    print("caught2", str(e))
print("done")
# --- expect ---
# cleanup
# caught boom
# plain cleanup
# caught2 plain
# done
