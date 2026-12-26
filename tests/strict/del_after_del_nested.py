# expect: is not defined (deleted above)
# BUG-2 (negative): reading a name after del in a nested block is rejected (CPython
# raises NameError; name state is not tracked at runtime, so error at compile time).
x: int = 5
del x
try:
    print(x)
except NameError:
    print('gone')
