# Container equality: when one side's element type is unknown, fixed-length tuple length still takes part in the comparison.
#
# Regression point: lower_container_eq degraded both sides to 'x' chains when one side's element chain was all 'x';
# that degradation may only affect how elements compare, never drop the length comparison -- chain_list_eq's
# `a->len != b->len` is the first chain-independent predicate.
#
# Comparison: python3 tests/run/container_eq_tuple_arity.py matches byte-for-byte.


def arity() -> None:
    a: tuple = (1, 2)
    print('arity-eq', a == (1, 2))
    print('arity-short', a == (1,))
    print('arity-long', a == (1, 2, 3))


def nested_tuple() -> None:
    c: tuple = ((1, 2), (3,))
    print('nested-tuple-eq', c == ((1, 2), (3,)))
    print('nested-tuple-ne', c == ((1, 2), (3, 4)))


def hetero_tuple() -> None:
    # Fixed-length heterogeneous tuples already degrade to 'x'; comparing with the same kind compares by content.
    h = (1, 'a')
    print('hetero-eq', h == (1, 'a'))
    print('hetero-ne', h == (1, 'b'))


arity()
nested_tuple()
hetero_tuple()

# --- expect ---
# arity-eq True
# arity-short False
# arity-long False
# nested-tuple-eq True
# nested-tuple-ne False
# hetero-eq True
# hetero-ne False
