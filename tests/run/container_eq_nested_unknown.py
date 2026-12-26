# Container equality: nested containers inside unknown elements compare recursively by content.
#
# When one side has unknown element type (list[unknown]) vs known list[str], lowering
# lowers both to all 'x' chains; runtime unknown_kind_value_eq compares nested containers recursively.
# Previously unknown elements compared by identity (False); now compared by content.
#
# Comparison: python3 tests/run/container_eq_nested_unknown.py matches byte-for-byte.


def nested_literal() -> None:
    inner: list = ['a']
    outer: list = [inner]
    print('nested-eq', outer == [['a']])
    print('nested-ne', outer == [['b']])


def nested_via_param(logs: list) -> None:
    logs.append(['a'])


def nested_param() -> None:
    x: list = []
    nested_via_param(x)
    print('param-eq', x == [['a']], x == [['b']])


nested_literal()
nested_param()

# --- expect ---
# nested-eq True
# nested-ne False
# param-eq True False
