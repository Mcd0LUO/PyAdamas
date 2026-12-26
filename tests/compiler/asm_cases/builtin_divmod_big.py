# builtin divmod big domain -- both sides widened to big then pa_big_floordiv +
# pa_big_mod + tuple.new{big, big}.
a: big = 1180591620717411303424
b: big = 9223372036854775808
print(divmod(a, 7))
print(divmod(-a, 7))
print(divmod(b, 3))
print(divmod(7, a))
