import threading

l = threading.Lock()
with l:
    print(l.locked())
print(l.locked())

l2 = threading.Lock()
with l2:
    print(l2.locked())
print(l2.locked())

# --- expect ---
# True
# False
# True
# False
