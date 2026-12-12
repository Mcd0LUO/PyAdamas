# R60 cov-exc2：isinstance 的异常类目标（内建名/自定义平异常类/富异常实例）。
# 内建名目标：静态类型是异常值 → 运行期 pa_is_exc 按异常父子链判；
# 静态已知非异常类型 → 常量折叠 false（stage0 同口径，实参不求值）。
class MyErr(Exception):
    pass


class Rich(Exception):
    code: int

    def __init__(self, code: int) -> None:
        self.code = code


def probe(n: int) -> int:
    try:
        if n == 0:
            raise ValueError("v")
        if n == 1:
            raise BlockingIOError("b")
        if n == 2:
            raise MyErr("m")
        return 0
    except Exception as e:
        print(isinstance(e, ValueError), isinstance(e, BlockingIOError))
        print(isinstance(e, OSError), isinstance(e, Exception))
        print(isinstance(e, MyErr), isinstance(e, BaseException))
        print(isinstance(e, int), isinstance(e, str), isinstance(e, object))
        return 1


a = probe(0)
b = probe(1)
c = probe(2)
print(a, b, c)

r = Rich(5)
print(isinstance(r, Exception), isinstance(r, BaseException))
print(isinstance(r, OSError), isinstance(r, str))
