# Float variable in a try body: assigned then used within the same try body (pre-existing bug fixed in phase B5).
#
# Root cause: TypeChecker::stmt_try merges the static type of a variable first assigned in the try body with the try
# entry type (then a hoisted unknown) into unknown, so the slot stores unknown and floats are boxed as CPYFLOAT;
# but the use site in the try body still lowers with the concrete type (float) -- reading must unbox per the storage type
# (AnyToF64), otherwise boxed words are used as doubles (printing garbage like 5e-310).
#
# Covers: minimal shape, multiple assignments in one body, use in arithmetic/comparison/f-strings, try/except/
# finally and nested try, int/str/list controls, handler reads after an exception is really raised,
# return inside try, closure (cell) reads, module-level global, and 'use after the try body'.

def minimal() -> None:
    try:
        x = 2.0 + 3.0
        print("min", x)
    except ZeroDivisionError:
        print("min-caught")


def expr_use() -> None:
    try:
        x = 2.0 + 3.0
        print("expr", x + 1.0, x * 2.0, x > 4.0, -x)
    except ZeroDivisionError:
        print("expr-caught")


def multi_assign() -> None:
    try:
        x = 1.0
        x = x + 1.0
        x = x * 3.0
        print("multi", x)
    except ZeroDivisionError:
        print("multi-caught")


def finally_case() -> None:
    try:
        x = 2.0 + 3.0
        print("fin", x)
    except ZeroDivisionError:
        print("fin-caught")
    finally:
        print("fin-finally")


def nested_case() -> None:
    try:
        x = 1.5 + 1.0
        try:
            y = x * 2.0
            print("nest", x, y)
        except ValueError:
            print("nest-inner")
    except ZeroDivisionError:
        print("nest-outer")


def int_case() -> None:
    try:
        n = 2 + 3
        print("int", n, n + 1)
    except ZeroDivisionError:
        print("int-caught")


def str_case() -> None:
    try:
        s = "ab" + "cd"
        print("str", s)
    except ZeroDivisionError:
        print("str-caught")


def list_case() -> None:
    try:
        v = [1.0, 2.0]
        print("list", v[1])
    except ZeroDivisionError:
        print("list-caught")


def fstring_case() -> None:
    try:
        x = 2.0 + 3.0
        print(f"fs {x}")
    except ZeroDivisionError:
        print("fs-caught")


def except_reads_value() -> None:
    try:
        x = 6.0 * 1.5
        raise ValueError("boom")
    except ValueError:
        print("exc", x)


def return_in_try(flag: bool) -> float:
    try:
        x = 2.0 + 3.0
        if flag:
            return x * 2.0
    except ZeroDivisionError:
        return -1.0
    return x


def cell_case() -> None:
    try:
        x = 2.0 + 3.0

        def inner() -> None:
            print("cell", x + 1.0)

        inner()
    except ZeroDivisionError:
        print("cell-caught")


def global_case() -> None:
    global gx
    try:
        gx = 2.0 + 3.0
        print("global", gx)
    except ZeroDivisionError:
        print("global-caught")


def after_try() -> None:
    try:
        x = 2.0 + 3.0
    except ZeroDivisionError:
        print("after-caught")
    y = x + 1.0
    print("after", x, y)


minimal()
expr_use()
multi_assign()
finally_case()
nested_case()
int_case()
str_case()
list_case()
fstring_case()
except_reads_value()
r1 = return_in_try(True)
r2 = return_in_try(False)
print("ret", r1, r2)
cell_case()
global_case()
after_try()
print("global-after", gx)

# --- expect ---
# min 5.0
# expr 6.0 10.0 True -5.0
# multi 6.0
# fin 5.0
# fin-finally
# nest 2.5 5.0
# int 5 6
# str abcd
# list 2.0
# fs 5.0
# exc 9.0
# ret 10.0 5.0
# cell 6.0
# global 5.0
# after 5.0 6.0
# global-after 5.0
