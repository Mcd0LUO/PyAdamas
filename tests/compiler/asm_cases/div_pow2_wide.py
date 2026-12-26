# divisor is a positive power of two beyond imm32 (2^31): materialized constant vreg still
# takes the shift/mask fast path (stage0 DIVPOW2WIDE): % is andq, // is sarq,
# negative/boundary values match CPython bit for bit.
x = 123456789
y = -123456789
z = 2147483647
print(x % 2147483648)
print(y % 2147483648)
print(x // 2147483648)
print(y // 2147483648)
print(z % 2147483648)
print(-2147483648 % 2147483648)
print(-2147483648 // 2147483648)
