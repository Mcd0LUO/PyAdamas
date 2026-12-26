# mixed-element list literal => list[unknown] (stage0 join degradation).
# element ownership follows each static type (heap retain / unknown RcIncUnknown / scalars untouched),
# subscript read static type unknown, in uses generic ListContains (key_kind=3).


xs = ['a', 1, 2.5]
print('len', len(xs))
print('zero', xs[0])
print('one', xs[1])
print('has_a', 'a' in xs)
print('has_1', 1 in xs)
print('has_z', 'z' in xs)