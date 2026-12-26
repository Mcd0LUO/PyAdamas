# Nested list literal equality inside functions must compare recursively by content (P0-2).
#
# Historical shape: comparing `outer: list = [inner]` with `[['a']]` inside a function, the selfhost frontend
# inferred element types too narrowly (list[list[unknown]] vs list[str]), equality degraded to shallow
# pointer comparison -> False (CPython True). Top-level version did not reproduce, must be in a function.
#
# Covers: nested literal equality, one level deeper, mixed element nesting, nested list appended
# via function parameter, nested lists in dict values. Output is plain text, byte-identical with CPython 3.14.

def nested_literal() -> None:
    inner: list = ['a']
    outer: list = [inner]
    print('nested-eq', outer == [['a']])
    print('nested-ne', outer == [['b']])
    print('nested-len', len(outer), len(outer[0]))
    deep: list = [[['x']]]
    print('deep-eq', deep == [[['x']]], deep == [[['y']]])
    mixed: list = [[1, 2], ['a']]
    print('mixed-eq', mixed == [[1, 2], ['a']], mixed == [[1, 3], ['a']])


def nested_via_param(logs: list) -> None:
    logs.append(['a'])


def nested_param() -> None:
    x: list = []
    nested_via_param(x)
    print('param-eq', x == [['a']], x == [['b']])


def nested_in_dict() -> None:
    d: dict = {}
    d['k'] = [['z']]
    print('dict-eq', d == {'k': [['z']]}, d['k'] == [['z']])


nested_literal()
nested_param()
nested_in_dict()

# --- expect ---
# nested-eq True
# nested-ne False
# nested-len 1 1
# deep-eq True False
# mixed-eq True False
# param-eq True False
# dict-eq True True
