import threading

l = threading.Lock()
with l as held:
    print(held.locked())
print(l.locked())

with threading.Lock() as l2:
    print(l2.locked())
print(l2.locked())

# --- expect ---
# True
# False
# True
# False
