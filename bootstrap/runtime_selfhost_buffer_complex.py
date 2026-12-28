# CPython oracle for P2-06 complex arithmetic kernels.
# Buffer accessors are verified directly in test_runtime_selfhost_buffer_complex.py.
a = complex(3.5, -2.25)
b = complex(-1.5, 4.0)
z = complex(0.0, 0.0)

print(str(a + b))
print(str(a - b))
print(str(a * b))
print(str(a / b))
print(str(-a))
print(str(a.conjugate()))
print(a == b, a == complex(3.5, -2.25), a != b)
print(bool(a), bool(z), bool(complex(0.0, 1.0)), bool(complex(-0.0, -0.0)))

try:
    print(str(a / z))
except ZeroDivisionError as e:
    print("zdiv", len(str(e)) > 0)
