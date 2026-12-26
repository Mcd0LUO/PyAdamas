# T[N] array variable declaration: T is element width, N is element count, symbol address is non-null.
cimport carrayvar as c

print(c.vals_addr() == c.vals3)

# Symbol address is a compile-time constant, no None check needed
print(c.vals3[0], c.vals3[1], c.vals3[2])
c.vals3[1] = 99
print(c.vals3[1])

print(c.vals64[0], c.vals64[2])

# --- expect ---
# True
# 10 20 30
# 99
# 100 300
