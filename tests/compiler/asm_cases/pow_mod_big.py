# builtin pow -- 2-arg scalar bin.pow, 3-arg (all int / with big) big modular pow.
print(pow(2, 10))
print(pow(2.0, 3))
print(pow(2, 10, 1000))
b: big = 123456789012345678901234567890
print(pow(b, 5, 1000000007))
print(pow(2, 100, 1000000007))
