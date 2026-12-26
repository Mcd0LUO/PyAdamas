# isinstance with exception class target (builtin name / flat custom class / rich exception instance).
# builtin name target: static type is an exception -> runtime pa_is_exc checks the exception chain;
# statically known non-exception type -> constant-folded false (arg not evaluated, stage0 same).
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
