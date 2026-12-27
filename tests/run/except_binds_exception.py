# except E as e: e has static type E -- rich exception classes are checked through
# their class method surface, builtin exceptions are handled as Exception values;
# except (A, B) as e uses that type when all branches share it.
#
# Note: member access on builtin exception values stays permissive (CPython lets
# you attach arbitrary attributes to exception instances; a closed member table
# would reject idioms like e.errno / e.user_id).


class MyErr(Exception):
    code: int

    def __init__(self, code: int) -> None:
        self.code = code

    def info(self) -> str:
        return "info:" + str(self.code)


def need_int(x: int) -> None:
    print(x)


def check(mode: int) -> None:
    try:
        if mode == 0:
            raise MyErr(3)
        raise ValueError("v")
    except MyErr as e:
        # Rich exception: fields and methods resolve through the class method surface.
        print(e.info(), e.code)
    except (ValueError, TypeError) as e:
        # Two builtin exception branches (both Exception values): str/args work.
        print(str(e), e.args)


check(0)
check(1)

# e's type really is E: passing it as int to a parameter is a type error (intentionally not written here, see
# tests/strict/except_binds_exception_type.py）。
try:
    raise MyErr(9)
except MyErr as e:
    print(e.code + 1)

# --- expect ---
# info:3 3
# v ('v',)
# 10
