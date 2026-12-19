# threading.Lock 最小切片（0.953）：纯 Python 实现，非竞争语义与 CPython 一致。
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
