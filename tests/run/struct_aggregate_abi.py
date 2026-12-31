# Aggregate ABI: 16-byte two-float and 24-byte three-int structs.
cimport cstructabi as c

p = pair(1.5, 2.5)
q = pair(3.0, 4.0)
r = c.pair_add(p, q)
print(r.a)
print(r.b)

t = triple(1, 2, 3)
u = c.triple_sum(t)
print(u.a)
print(u.b)
print(u.c)

print(c.triple_mix(10, t, 20))

# By-value parameters mutate only the callee's copy (Win64 >8-byte structs pass by pointer to a copy).
pb = c.pair_bump(p)
print(p.a, p.b, pb.a, pb.b)
tb = c.triple_bump(t)
print(t.a, t.b, t.c, tb.a, tb.b, tb.c)

# extern variables: reading and writing back int / uint32 / float / bool
print(c.cvar_i)
c.cvar_i = 42
print(c.cvar_i)
print(c.cvar_u)
print(c.cvar_f)
c.cvar_f = 1.25
print(c.cvar_f)
print(c.cvar_b)
c.cvar_b = False
print(c.cvar_b)

# 4-byte pointer dereference: int32 sign extension, uint32 zero extension
pi = c.ptr_i32()
print(pi[0])
print(pi[1])
pi[0] = 9
print(pi[0])
pu = c.ptr_u32()
print(pu[0])
print(pu[1])

# --- expect ---
# 4.5
# 6.5
# 2
# 4
# 6
# 36
# 1.5 2.5 11.5 22.5
# 1 2 3 11 22 33
# 1234567890123
# 42
# 4294967295
# 2.5
# 1.25
# True
# False
# -5
# 7
# 9
# 4000000000
# 1
