# pysig_ret_specialized.py -- regression for two .pysig declaration capability gaps
#
# 1) @ret_specialized: return type specialized at call site by actual arg (ret_known=false),
#    random.choice/sample/choices declarations match hardcoded semantics;
# 2) literal expressiveness: seed INT64_MIN sentinel default, math.nan = float("nan").
import math
import random

# math.nan: declared value matches actual value (real NaN, not +inf)
print("nan_isnan", math.isnan(math.nan))
print("nan_ne_self", math.nan != math.nan)
print("inf_isinf", math.isinf(math.inf), math.inf > 0)

# seed default arg = INT64_MIN (no-arg call compiles and is deterministic)
random.seed()
random.seed(1234)
a = random.random()
random.seed(1234)
b = random.random()
print("seed_default_ok", a == b)

# @ret_specialized: choice return type is arg element type (assignable to annotated variable)
xs = [10, 20, 30]
v: int = random.choice(xs)
print("choice_int", v in xs)
s: str = random.choice(["a", "bb"])
print("choice_str", s in ["a", "bb"])

# sample / choices still return list (element type follows arg)
l = random.sample(xs, 2)
print("sample", len(l) == 2, l[0] in xs)
c = random.choices(xs, k=3)
print("choices", len(c) == 3, c[0] in xs)
# --- expect ---
# nan_isnan True
# nan_ne_self True
# inf_isinf True True
# seed_default_ok True
# choice_int True
# choice_str True
# sample True True
# choices True True
