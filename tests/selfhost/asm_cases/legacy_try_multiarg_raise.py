# 多位置实参 raise（老 setjmp try 路径：多参 raise 不进零开销表驱动保护区）
import configparser

try:
    raise configparser.MissingSectionHeaderError('f', 1, 'x\n')
except configparser.ParsingError as e:
    print('caught', e)

try:
    raise configparser.InterpolationMissingOptionError('a', 's', '%(zz)s', 'zz')
except configparser.InterpolationError as e:
    print('caught2', e)

try:
    raise configparser.NoSectionError('sec')
except configparser.MissingSectionHeaderError:
    print('wrong')
except Exception as e:
    print('other', e)
