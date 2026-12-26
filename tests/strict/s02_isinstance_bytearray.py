# expect: unsupported: isinstance target bytearray
# bytearray/memoryview have no separate representation here; frozenset is treated as set.
# They used to map to internal equivalents, so isinstance([1,2,3], bytearray) returned
# True, a false positive for a nonexistent type. Now explicitly unsupported.
x = [1, 2, 3]
print(isinstance(x, bytearray))
