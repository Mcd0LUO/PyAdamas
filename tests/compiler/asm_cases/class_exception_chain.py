# 异常继承链：自定义异常父类/内建父类两种捕获口径。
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
