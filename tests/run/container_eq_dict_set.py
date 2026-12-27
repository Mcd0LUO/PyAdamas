# dict / set equality: bare containers (dict[unknown]/set[unknown]) compared with concrete literals.
#
# Three defects (the first two were segfaults, the third a silent wrong value):
#
#  1. `x == {'k':'v'}` was always False -- lower_container_eq's Dict branch
#     returned kNoReg (pointer comparison) when the chains differed. Now like the list branch:
#     when one side is all 'x' both degrade to 'x' (degrade only, never upgrade).
#  2. dict mixed-key segfault -- chain_dict_eq interpreted a's keys with b's key_kind;
#     when b is a str table and a's keys are bare int it read the integer as PyAdamasStr* s->chash.
#     Now: incompatible kinds use raw(3) mode O(n^2) linear comparison (rare path).
#  3. The same set segfault -- chain_set_eq gets the same predicate.
#
# Comparison: python3 tests/run/container_eq_dict_set.py matches byte-for-byte.


def dict_via_param(d: dict) -> None:
    d['k'] = 'v'


def main() -> None:
    # 1) Bare dict variable compared with a literal after a bare dict parameter (baseline: False).
    x: dict = {}
    dict_via_param(x)
    print('dict-param', x == {'k': 'v'}, x == {'k': 'w'})

    # 2) Basic dict semantics.
    print('dict-basic', {'a': 1} == {'a': 1}, {'a': 1} == {'a': 2})
    print('dict-len', {'a': 1} == {'a': 1, 'b': 2})
    print('dict-empty', {} == {})
    print('dict-nested', {'a': [1, 2]} == {'a': [1, 2]})

    # 3) dict mixed keys: different kinds must compare unequal and **must not crash** (baseline segfault).
    a: dict = {}
    a[1] = 2
    b: dict = {}
    b['k'] = 1
    print('dict-cross', a == b)

    # 4) set: bare set variable with a literal.
    s: set = set()
    s.add(1)
    print('set-int', s == {1}, s == {2})
    t: set = set()
    t.add('x')
    print('set-str', t == {'x'})
    print('set-empty', set() == set())

    # 5) set across kinds: must not crash (baseline segfault).
    print('set-cross', s == {'a'})

    # 6) set literal with mixed keys.
    print('set-mixed', {1, 'a'} == {1, 'a'})


main()

# --- expect ---
# dict-param True False
# dict-basic True False
# dict-len False
# dict-empty True
# dict-nested True
# dict-cross False
# set-int True False
# set-str True
# set-empty True
# set-cross False
# set-mixed True
