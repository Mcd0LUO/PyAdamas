# exception inheritance chain: custom and builtin parent classes in except matching.
class MyError(ValueError):
    pass

class SubError(MyError):
    pass

def f() -> int:
    raise SubError("sub")

try:
    f()
except MyError as e:
    print("my", str(e))
try:
    f()
except ValueError as e:
    print("base", str(e))
print("end")
