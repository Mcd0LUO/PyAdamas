# Cross-module class method / static method calls (audit A8-2)
import kcm

print(kcm.K.cm())
print(kcm.K.sm())
k = kcm.K()
print(k.v)
print(k.cm())

# --- expect ---
# 5
# 6
# 7
# 5
