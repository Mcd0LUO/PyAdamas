# 平自定义异常类（pass 体）：按名抛出/按名捕获 + 父类捕获。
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
