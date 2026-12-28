# CPython oracle for P1-3b arbitrary-precision integer core arithmetic.
a = 1234567890123456789012345678901234567890
b = 987654321098765432109876543210987654321
c = -a
z = 0

print(a + b)
print(a - b)
print(b - a)
print(a + c)
print(a + z, z + b, a - z, z - b)
print(a * b)
print(c * b)
print(c * c)
print(a * z)
print(-a, -c, -z)
print(abs(a), abs(c), abs(z))
print(a == a, a < b, b < a, c < z, c < a, a > b)

# Limb-boundary carry/borrow checks (2^32, 2^64, 2^96, 2^128).
p = 79228162514264337593543950336
q = 18446744073709551616
print((p - 1) + 1)
print(p - 1)
print((p - 1) * (p - 1))
print((q - 1) + (q - 1))
