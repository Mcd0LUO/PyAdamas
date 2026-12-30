# print(flush=...) uses truthiness, not only bool scalars.
x: object = False
print("a", flush=0)
print("a", flush=None)
print("a", flush=False)
print("a", flush=True)
print("a", flush=x)
y: object = True
print("b", flush=y)

# --- expect ---
# a
# a
# a
# a
# a
# b
