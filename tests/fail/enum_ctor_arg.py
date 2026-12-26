# expect: enum 'Color' expects an int value, got 'str'
# Passing str to an int-valued enum used to compile and segfault at runtime
# (coerce silently accepted str and comparisons emitted pa_str_eq). Now rejected in
# typecheck (TypeChecker::check_enum_call, shared by local and cross-module calls).
from enum import Enum


class Color(Enum):
    RED = 1
    GREEN = 2


print(Color('RED'))
