# 老 setjmp try 里的裸 re-raise（多参 raise 使该 try 不能走零开销路径）
import configparser


def f() -> None:
    try:
        raise configparser.MissingSectionHeaderError('f', 1, 'x')
    except configparser.ParsingError as e:
        print('p', e)
        raise


try:
    f()
except Exception as e:
    print('outer', e)
