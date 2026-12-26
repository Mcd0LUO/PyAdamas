# expect: unsupported: C symbol keyword arguments
# C lazy calls have no prototype to check keyword names: keyword args are rejected in check.
from c import sqrt
print(sqrt(x=2.0))
