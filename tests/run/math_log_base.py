# math.log(x, base) and math.isclose(abs_tol=) contract.
#
# Both signatures used to take only 1 / 2 arguments: `math.log(8, 2)` reported 'takes 1 positional
# argument', and `isclose(..., abs_tol=)` reported an unknown keyword.
#
# Root cause was not pysig defaults (those were fine) but the **backend RtFn argument grouping table**:
# src/backend/call_rt.cpp grouped RtFn by hand to decide which xmm registers to use;
# MathLog was in the `f1` group (only 1 double), so the second argument got leftover garbage
# from the previous call. Moved it to the `f2` group and added gen_rt_f4 for isclose's 4-argument form.
#
# math.log's second argument uses 0 as a 'natural log' sentinel (CPython's default is e, but
# log(x)/log(e) has rounding error), so `math.log(x)` output is bit-identical.
import math

print(math.log(8, 2))
print(math.log(1000, 10))
print(math.log(256, 2))

# The one-argument form is still natural log (bit-identical with before the fix)
print(round(math.log(100), 6))

# isclose rel_tol / abs_tol
print(math.isclose(1.0, 1.05, abs_tol=0.1))
print(math.isclose(1.0, 1.05))
print(math.isclose(1.0, 1.0 + 1e-12))
print(math.isclose(1.0, 1.05, rel_tol=0.1))

# --- expect ---
# 3.0
# 2.9999999999999996
# 8.0
# 4.60517
# True
# False
# True
# True
