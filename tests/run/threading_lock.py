# threading.Lock minimal slice : pure Python implementation, uncontended semantics match CPython.
import threading

l = threading.Lock()
print(l.locked())
l.acquire()
print(l.locked())
print(l.acquire(blocking=False))
l.release()
print(l.locked())
with l:
    print(l.locked())
print(l.locked())

# --- expect ---
# False
# True
# False
# False
# True
# False
