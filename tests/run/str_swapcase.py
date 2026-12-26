# str.swapcase().
#
# Typecheck already allowed it (in `call_method_table`), but lowering reported
# `str method 'swapcase' is not supported by the code generator yet` ——
# name table and implementation disagreed.
#
# Implementation: added `StrOp::SwapCase` + runtime case (same as capitalize/title:
# only ASCII bytes changed, multibyte sequences kept as-is, so UTF-8 is not broken).
print('Hello'.swapcase())
print('aBcD'.swapcase())
print('Hello World'.swapcase())
print('abc'.swapcase())
print('ABC'.swapcase())
print(''.swapcase())
print('123!@#'.swapcase())

# --- expect ---
# hELLO
# AbCd
# hELLO wORLD
# ABC
# abc
# 
# 123!@#
