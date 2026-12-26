# bare re-raise in legacy setjmp try (multi-arg raise keeps this try off the zero-cost path)
import configparser


def f() -> None:
    try:
        raise configparser.MissingSectionHeaderError('f', 1, 'x')
    except configparser.ParsingError as e:
        print('p')
        raise


try:
    f()
except Exception as e:
    print('outer')
