# C float (single precision) marshaling: the .cpya float32 kind. The PyAdamas side stays double,
# the call boundary uses cvtsd2ss/cvtss2sd; cdecl now generates float32 from C headers too.
# Struct fields support float32 as well (4 bytes/4-align, two floats share one SSE block).
cimport cfloat32 as f

print(f.f32_mul(1.5, 2.25))
print(f.f32_of_int(7))
# double -> float -> double: single-precision rounding is visible
print(f.f32_roundtrip(3.141592653589793))
print(f.f32_global)
p = f.f32_arr_ptr()
print(p[0], p[1], p[2])
p[1] = 9.5
print(p[1])

# float32 fields: construction (f64->f32 write), pass/return by value, pointer field read/write
q = fpair(1.5, 2.5)
print(q.x, q.y)
print(f.fpair_add(q))
r = f.fpair_make(2.5, 3.5)
print(r.x, r.y)
print(f.fpair_add(r))
s = f.fpair_ptr()
print(s.x, s.y, f.fpair_ptr_add(s))
s.x = 8.5
print(s.x, s.y, f.fpair_ptr_add(s))
# --- expect ---
# 3.375
# 3.5
# 3.1415927410125732
# 2.5
# 1.25 2.5 3.75
# 9.5
# 1.5 2.5
# 4.0
# 2.5 3.5
# 6.0
# 7.25 0.5 7.75
# 8.5 0.5 9.0
