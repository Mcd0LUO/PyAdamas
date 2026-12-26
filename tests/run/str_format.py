# str.format() -- compile-time literal format string + positional fields.
#
# Previously reported `str method 'format' is not supported by the code generator yet`.
# Implementation: format string must be a compile-time literal, split at compile time into literal chunks + positional fields; args are
# evaluated once each in source order; each field uses the same Fmt* as f-strings by static type (empty spec, always
# returns a newly allocated string), then StrConcat joins them. No new runtime code.
#
# Supported: `{}` auto numbering, `{0}` explicit index, `{{`/`}}` escaping.
# Unsupported (clear error pointing to f-string): format specifiers, `{!r}` conversion, keyword fields,
# attribute/index fields, non-literal format strings.

print('{} {}'.format(1, 2))
print('{0}-{1}'.format('a', 'b'))
print('{1} {0}'.format('x', 'y'))
print('{0} {0}'.format('rep'))
print('{{}}'.format())
print('{{{}}}'.format(7))
print('no fields'.format())
print('a{}b{}c'.format(1, 2))

# Extra positional args are silently ignored (CPython behavior)
print('{}'.format(1, 2, 3))

# str conversion per type (via Fmt*, same engine as f-string)
print('{}'.format(None))
print('{}'.format(True))
print('{}'.format(1.5))
print('{}'.format(-0.0))
print('{}'.format('s'))

# Each argument evaluated only once
count = 0

def f() -> str:
    global count
    count += 1
    return 'v'

print('{0} {0}'.format(f()), count)

# Format specifier (static spec passed as-is to runtime fmt_parse -- same path as f-string)
print('[{:>5}]'.format(42))
print('[{:<5}]'.format(42))
print('[{:^6}]'.format(42))
print('[{:d}]'.format(42))
print('[{:05d}]'.format(42))
print('[{:x}]'.format(255))
print('[{:#x}]'.format(255))
print('[{:,}]'.format(1234567))
print('[{:.2f}]'.format(3.14159))
print('[{:8.3f}]'.format(2.5))
print('[{:>8}]'.format('ab'))
print('[{:.3}]'.format('abcdef'))
print('[{:e}]'.format(1234.5))
print('[{:%}]'.format(0.25))
print('[{:+d}]'.format(7))

# Conversion `!s` / `!r`: CPython field grammar order is `{name!conv:spec}`.
# `!r` is supported only for str and numeric types -- `pa_repr_any` returns raw char*, which for containers
# would print a pointer (the existing f-string `{x!r}` defect for list), so deliberately unsupported.
print('{!r}'.format('hi'))
print('{!s}'.format(42))
print('{!r:>8}'.format('hi'))
print('{!r}'.format(42))
print('{!s:^6}'.format('ab'))

# --- expect ---
# 1 2
# a-b
# y x
# rep rep
# {}
# {7}
# no fields
# a1b2c
# 1
# None
# True
# 1.5
# -0.0
# s
# v v 1
# [   42]
# [42   ]
# [  42  ]
# [42]
# [00042]
# [ff]
# [0xff]
# [1,234,567]
# [3.14]
# [   2.500]
# [      ab]
# [abc]
# [1.234500e+03]
# [25.000000%]
# [+7]
# 'hi'
# 42
#     'hi'
# 42
#   ab  
