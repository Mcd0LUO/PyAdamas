# unsupported: raise rich exception from cause
class MyError(Exception):
    def __init__(self, code: int):
        self.code = code


try:
    raise MyError(1) from ValueError("x")
except MyError:
    pass
