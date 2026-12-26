# expect: unsupported: unknown name totally_undefined_xyz
# Undefined module-level names: check stays lenient (stdlib baseline needs it), but build/run must error.
# Otherwise it lowers to a zero-initialized global and silently computes 0 instead of NameError.
print(totally_undefined_xyz)
