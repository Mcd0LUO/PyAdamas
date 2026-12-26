# flat custom exception class (pass body): raise by name / catch by name + parent catch.
class MyError(Exception):
    pass

def f(n: int) -> int:
    if n < 0:
        raise MyError("neg")
    return n

try:
    print(f(3))
    print(f(-1))
except MyError as e:
    print("caught", str(e))
try:
    f(-2)
except Exception as e:
    print("parent", str(e))
print("done")
