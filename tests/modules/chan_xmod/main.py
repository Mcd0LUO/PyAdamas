# Cross-module channel (Chan[T] annotation) + cross-module go.
import vtmod

ch = make_chan(int, 1)
h = go vtmod.producer(ch)
print(ch.recv())
print(vtmod.plain(7))

# --- expect ---
# 42
# 14
