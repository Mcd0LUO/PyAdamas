# Cross-module: full resolution of builtin getattr()/hasattr() on both sides.
import defmod

p = defmod.make(7)
k_base = "base"
k_tag = "tag"
k_nope = "nope"
# Non-literal getattr in the defining module: static field / dict / __getattr__ / default
print(defmod.lookup(p, k_base, -1))
print(defmod.lookup(p, k_tag, -1))
print(defmod.lookup(p, k_nope, -1))
print(defmod.has(p, k_base), defmod.has(p, k_tag), defmod.has(p, k_nope))
# Importer's own non-literal getattr/hasattr (same runtime metadata across modules)
print(getattr(p, k_base), getattr(p, k_tag), getattr(p, k_nope))
print(hasattr(p, k_base), hasattr(p, k_tag), hasattr(p, k_nope))
# Class without hooks: static fields resolve, missing attrs use default / False
q = defmod.make_plain(3)
qk = "x"
qn = "missing"
print(defmod.lookup_plain(q, qk, -1))
print(defmod.lookup_plain(q, qn, -5))
print(defmod.has_plain(q, qk), defmod.has_plain(q, qn))
print(getattr(q, qk), getattr(q, qn, -7))
print(hasattr(q, qk), hasattr(q, qn))
# --- expect ---
# 7
# 10
# 42
# True True True
# 7 10 42
# True True True
# 3
# -5
# True False
# 3 -7
# True False
