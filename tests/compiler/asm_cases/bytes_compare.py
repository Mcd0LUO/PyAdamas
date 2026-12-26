# bytes ==/!= (same cmp.* IR, backend pa_bytes_eq compares contents).
a = bytes([1, 2, 3])
b = bytes([1, 2, 3])
c = bytes([1, 2])
print(a == b, a != b, a == c, a != c)
