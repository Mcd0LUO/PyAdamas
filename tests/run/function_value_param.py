# Function-value parameter calls: unannotated parameters gain a function type from call-site evidence (including unannotated params/returns of passed functions),
# indirect calls return correct results; function values held in variables work the same way.
def mysum(a):
    return 1.0


def apply_one(func, x):
    return func(x)


print(apply_one(mysum, [1.0, 2.0]))


def double(x: int) -> int:
    return x * 2


def apply_int(func, x):
    return func(x)


print(apply_int(double, 21))
f = double
print(apply_int(f, 4))

# --- expect ---
# 1.0
# 42
# 8
