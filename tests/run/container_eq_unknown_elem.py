# Container equality: when one side's element type is unknown (list[unknown]) it must not fall back to pointer comparison.
#
# Background (old docs, removed, section 10.9): after a bare-container parameter narrowed its element type, the caller's
# variable could still be list[unknown] -- the two element chains differed and lowering fell back to
# pointer comparison (kNoReg), so `x == ['fin']` was always False.
#
# Fix: when the chains differ and one side is all 'x', both sides use the 'x' chain -- runtime's
# unknown_kind_value_eq first checks pa_unknown_is_heap then compares by content, so it neither dereferences
# integers as pointers nor fails to compare heap strings.
#
# Comparison: python3 tests/run/container_eq_unknown_elem.py matches byte-for-byte.


def fill_str(log: list) -> None:
    log.append('fin')


def fill_int(log: list) -> None:
    log.append(1)


def main() -> None:
    # A bare list variable passed through a bare list parameter stays list[unknown], compared with a list[str] literal.
    a: list = []
    fill_str(a)
    print('str-eq', a == ['fin'])
    print('str-ne', a == ['other'])

    # Same shape holding ints: must not crash and must not compare equal.
    b: list = []
    fill_int(b)
    print('int-eq', b == ['fin'])

    # Existing behavior when both sides are unknown is unchanged.
    print('both-unknown', [1, 's'] == [1, 's'])
    print('unknown-vs-int', [1, 's'] == [1, 2])

    # The typed path is unaffected.
    c: list[str] = ['fin']
    print('typed', c == ['fin'])


main()

# --- expect ---
# str-eq True
# str-ne False
# int-eq False
# both-unknown True
# unknown-vs-int False
# typed True
