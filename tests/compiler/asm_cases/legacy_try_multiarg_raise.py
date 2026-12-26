# multi-positional-arg raise (legacy setjmp try path: multi-arg raise stays off the table-driven path)
import configparser

try:
    raise configparser.MissingSectionHeaderError('f', 1, 'x')
except configparser.ParsingError as e:
    print('caught')

try:
    raise configparser.InterpolationMissingOptionError('a', 's', '%(zz)s', 'zz')
except configparser.InterpolationError as e:
    print('caught2')

try:
    raise configparser.NoSectionError('sec')
except configparser.MissingSectionHeaderError:
    print('wrong')
except Exception as e:
    print('other')
