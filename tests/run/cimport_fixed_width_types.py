# cimport narrow/unsigned C types
# mapped to fixed-width TyKind: char/i8, short/i16, uchar/u8, ushort/u16, uint64(u)/u64.
# Coverage: constants, args/returns (sign/zero extension), global variable read/write, ptr[T] dereference,
# by-value struct fields (1/2/8-byte widths), callback trampolines (C-side narrow args promoted by width).
# Existing int/int32/uint32 still map to default int (promotion semantics unchanged); narrowing args need a cast,
# in-range literals coerce implicitly (counterexamples f77/f78). Expected values follow the C semantic model.

cimport cfixedint as f

print(f.CMAX, f.UMAX, f.U64MAX)
print(f.char_id(-128), f.char_id(127), f.char_neg())
print(f.short_id(-32768), f.short_id(32767), f.short_min())
print(f.uchar_id(255), f.uchar_max())
print(f.ushort_id(65535), f.ushort_max())
print(f.u64_id(18446744073709551615), f.u64_max())
print(f.u64_add(18446744073709551615, 1))
print(f.char_global, f.ushort_global, f.u64_global)
f.char_global = 100
f.ushort_global = 1000
f.u64_global = 9223372036854775808
print(f.char_global, f.ushort_global, f.u64_global)
p = f.char_arr()
print(p[0], p[1], p[2])
q = f.u64_arr()
print(q[0], q[1])
m = f.struct_make(-1, -2, 255, 65535, 18446744073709551615)
print(m.c, m.s, m.uc, m.us, m.u64)


def cb(c: i8, s: i16, uc: u8, us: u16, u: u64) -> u64:
    return u + cast_u64(c) + cast_u64(s) + cast_u64(uc) + cast_u64(us)


print(f.cb_call(cb))
print(type(f.char_neg()) == int, isinstance(f.u64_max(), int))
# --- expect ---
# 127 255 18446744073709551615
# -128 127 -1
# -32768 32767 -32768
# 255 255
# 65535 65535
# 18446744073709551615 18446744073709551615
# 0
# -5 65535 18446744073709551615
# 100 1000 9223372036854775808
# -128 0 127
# 9223372036854775808 18446744073709551615
# -1 -2 255 65535 18446744073709551615
# 65786
# True True
