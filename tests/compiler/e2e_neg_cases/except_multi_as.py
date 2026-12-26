# negative case: PEP 758 except A, B as e: is still illegal (Python 2 legacy),
# must report a syntax error and fail closed (stage0 syntax check asks for parentheses).
try:
    print(1)
except ValueError, KeyError as e:
    print(e)
