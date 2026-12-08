# isinstance(e, Exception)（0.954）：此前第二参报 must be a class or builtin type。
try:
    raise ValueError("boom")
except ValueError as e:
    print(isinstance(e, ValueError), isinstance(e, Exception), isinstance(e, KeyError))

print(isinstance(1, int), isinstance("a", Exception))
print(isinstance(1, type(1)))

# --- expect ---
# True True False
# True False
# True
