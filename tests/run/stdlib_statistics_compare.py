# statistics suite: central tendency, mode, spread, quantiles, edge cases
# Sections: central tendency, mode, spread, mean/quantiles, two-variable, edge cases

# -- Central tendency --

# stdlib/statistics central tendency compared with CPython 3.14
#
# Coverage: mean/fmean (including fsum-sensitive large-number cancellation), median/median_low/median_high,
# median_grouped (default interval / explicit interval / single point), empty data and error types.
# This module standardizes on float: mean/median of int data return float (CPython keeps
# int), so float data is compared here; error cases verify with try/except ValueError that
# StatisticsError is a ValueError subclass.
import statistics
from statistics import StatisticsError

xs = [1.0, 2.0, 3.0, 4.0]
print(statistics.mean(xs))
print(statistics.fmean(xs))
print(statistics.mean([-1.0, 2.5, 3.25, 5.75]))
print(statistics.mean([1e50, 1.0, -1e50]))
print(statistics.mean([1.0]))
# Precision boundary: CPython exact rationals give 0.2, this module's fsum-then-divide gives 0.19999999999999998
print(statistics.mean([0.1, 0.2, 0.3]))
print(statistics.fmean([1e50, 1.0, -1e50]))
print(statistics.fmean([1.0]))
print(statistics.mean([1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]))

print(statistics.median(xs))
print(statistics.median([1.0, 3.0, 5.0]))
print(statistics.median([1.0, 3.0, 5.0, 7.0]))
print(statistics.median([5.0]))
print(statistics.median_low(xs))
print(statistics.median_low([1.0, 3.0, 5.0]))
print(statistics.median_high(xs))
print(statistics.median_high([1.0, 3.0, 5.0]))

print(statistics.median_grouped([2.0, 2.0, 3.0, 3.0, 3.0, 4.0]))
print(statistics.median_grouped([1.0, 2.0, 3.0, 4.0]))
print(statistics.median_grouped([1.0, 2.0, 3.0, 4.0], 2.0))
print(statistics.median_grouped([1.0, 2.0, 3.0, 3.0, 4.0, 5.0], 10.0))
print(statistics.median_grouped([5.0]))

# Error cases: empty data
for name in ["mean", "fmean", "median", "median_low", "median_high",
             "median_grouped"]:
    try:
        if name == "mean":
            statistics.mean([])
        elif name == "fmean":
            statistics.fmean([])
        elif name == "median":
            statistics.median([])
        elif name == "median_low":
            statistics.median_low([])
        elif name == "median_high":
            statistics.median_high([])
        else:
            statistics.median_grouped([])
    except ValueError:
        print(name, "empty-error")

try:
    statistics.mode([])
except ValueError:
    print("mode empty-error")

# -- Mode --

# mode/multimode compared with CPython 3.14
#
# Semantics: on a tie mode returns the **first occurring** value (CPython 3.14 semantics; 3.8-3.10 raised
# StatisticsError; that old behavior is not kept); multimode returns all modes in first-occurrence order,
# empty data returns []. pa only supports list[int] (list[object] has a known defect representing float elements,
# see the stdlib/statistics.py module header).
import statistics

print(statistics.mode([1, 1, 2, 3, 3, 3, 3, 4]))
print(statistics.mode([3, 1, 3, 2, 3]))
print(statistics.mode([1, 1, 2, 2]))
print(statistics.mode([5]))
print(statistics.mode([-1, -1, -2]))
print(statistics.mode([7, 7, 7]))

print(statistics.multimode([1, 1, 2, 2, 3, 3, 3]))
print(statistics.multimode([3, 3, 1, 1, 2]))
print(statistics.multimode([3, 3, 1, 1, 2, 2]))
print(statistics.multimode([1, 2, 3]))
print(statistics.multimode([5]))
print(statistics.multimode([]))
print(statistics.multimode([-2, -2, -1, -1]))

try:
    statistics.mode([])
except statistics.StatisticsError as e:
    print("mode-empty", type(e).__name__)

# -- Spread --

# pvariance/variance/pstdev/stdev compared with CPython
#
# Coverage: population/sample degrees of freedom, mu/xbar explicit mean, single-point/empty data errors, large-number cancellation.
# Precision boundary (see stdlib/statistics.py header): CPython uses exact Fraction intermediates,
# this module uses float+fsum; variance of [1e50,1,-1e50] is bit-identical, but pvariance
# differs by 1 ulp (this module 6.666666666666668e+99 / CPython 6.666666666666667e+99).
import statistics

print(statistics.pvariance([1.0, 2.0, 3.0, 4.0]))
print(statistics.variance([1.0, 2.0, 3.0, 4.0]))
print(statistics.pstdev([1.0, 2.0, 3.0, 4.0]))
print(statistics.stdev([1.0, 2.0, 3.0, 4.0]))
print(statistics.pvariance([1.0, 2.0, 3.0, 4.0], 2.5))
print(statistics.variance([1.0, 2.0, 3.0, 4.0], 2.5))
print(statistics.pvariance([1.0, 2.0, 3.0, 4.0], mu=2.5))
print(statistics.variance([1.0, 2.0, 3.0, 4.0], xbar=2.5))
print(statistics.pvariance([1.0, 2.0, 2.0, 4.0, 4.0, 4.0, 5.0, 6.0]))
print(statistics.variance([2.75, 1.75, 1.25, 0.25, 0.5, 1.25, 3.5]))
print(statistics.pvariance([5.0]))
print(statistics.pstdev([5.0]))
print(statistics.stdev([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]))
print(statistics.pstdev([1.5, 2.5, 2.5, 2.75, 3.25, 4.75]))

# Large-number cancellation / small numbers
print(statistics.variance([1e50, 1.0, -1e50]))
# Precision boundary: CPython 6.666666666666667e+99, this module rounds the mean first and differs by 1 ulp
print(statistics.pvariance([1e50, 1.0, -1e50]))
print(statistics.variance([0.1, 0.2, 0.3]))
print(statistics.pvariance([0.1, 0.2, 0.3]))

# Error cases
try:
    statistics.pvariance([])
except ValueError:
    print("pvariance-empty")
try:
    statistics.pstdev([])
except ValueError:
    print("pstdev-empty")
try:
    statistics.variance([])
except ValueError:
    print("variance-empty")
try:
    statistics.variance([1.0])
except ValueError:
    print("variance-single")
try:
    statistics.stdev([])
except ValueError:
    print("stdev-empty")
try:
    statistics.stdev([1.0])
except ValueError:
    print("stdev-single")

# -- Mean and quantiles --

# geometric_mean/harmonic_mean/quantiles compared with CPython
#
# Coverage: geometric mean (0/negative/empty, large/small numbers), harmonic mean (0/negative/single point/empty),
# quantiles inclusive/exclusive, single-point data, n<1 and unknown method.
# Precision/type boundaries (see stdlib/statistics.py header):
# - geometric_mean uses fsum(log)+exp like CPython 3.14, bit-identical.
# - harmonic_mean: CPython sums exact fractions, this module approximates with fsum: [40,60] gives
#   47.99999999999999 (CPython 48.0); with 0 CPython returns int 0, this module 0.0
#   (wrapped in float() to align printed output).
# - quantiles on both sides use the same double interpolation formula, bit-identical.
import statistics

print(statistics.geometric_mean([1.0, 4.0, 16.0]))
print(statistics.geometric_mean([54.0, 24.0, 36.0]))
print(statistics.geometric_mean([1.0, 0.0, 4.0]))
print(statistics.geometric_mean([2.0]))
print(statistics.geometric_mean([0.5, 2.0]))

# Precision boundary: CPython sums 1/x exactly to get 48.0, this module's fsum gives 47.99999999999999
print(statistics.harmonic_mean([40.0, 60.0]))
print(statistics.harmonic_mean([1.0, 2.0, 3.0, 4.0]))
print(statistics.harmonic_mean([5.0]))
print(float(statistics.harmonic_mean([0.0, 2.0])))
print(float(statistics.harmonic_mean([0.0, 0.0])))
print(statistics.harmonic_mean([2.5, 5.0]))

print(statistics.quantiles([1.0, 2.0, 3.0, 4.0], n=4))
print(statistics.quantiles([1.0, 2.0, 3.0, 4.0], n=4, method="inclusive"))
print(statistics.quantiles([1.0, 2.0, 3.0, 4.0, 5.0], n=2))
print(statistics.quantiles([1.0, 2.0, 3.0, 4.0, 5.0], n=5,
                           method="inclusive"))
print(statistics.quantiles([1.0, 2.0], n=4))
print(statistics.quantiles([1.0, 2.0], n=5, method="inclusive"))
print(statistics.quantiles([7.0], n=3))
print(statistics.quantiles([1.0, 2.0, 3.0], n=1))
print(statistics.quantiles(list(range(1, 11)), n=4))
print(statistics.quantiles(list(range(1, 11)), n=10))

# Error cases
try:
    statistics.geometric_mean([])
except ValueError:
    print("geometric-empty")
try:
    statistics.geometric_mean([1.0, -1.0])
except ValueError:
    print("geometric-negative")
try:
    statistics.harmonic_mean([])
except ValueError:
    print("harmonic-empty")
try:
    statistics.harmonic_mean([1.0, -1.0])
except ValueError:
    print("harmonic-negative")
try:
    statistics.quantiles([], n=4)
except ValueError:
    print("quantiles-empty")
try:
    statistics.quantiles([1.0, 2.0], n=0)
except ValueError:
    print("quantiles-n0")
try:
    statistics.quantiles([1.0, 2.0], n=4, method="weird")
except ValueError as e:
    print("quantiles-method", type(e).__name__)

# -- Two-variable statistics --

# covariance/correlation/linear_regression compared with CPython
#
# Coverage: sample covariance, Pearson/Spearman correlation (including tied ranks), linear regression
# (ordinary/through-origin proportional), fields and repr, error cases (mismatched lengths/too few points/
# constant input/unknown method). On pa, linear_regression returns a LinearRegression class
# (slope/intercept fields + CPython-like repr), not a namedtuple: do not unpack.
import statistics

x = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
y = [1.0, 2.0, 3.0, 1.0, 2.0, 3.0, 1.0, 2.0, 3.0]

print(statistics.covariance(x, y))
print(statistics.covariance([1.0, 2.0, 3.0], [1.0, 2.0, 4.0]))
print(statistics.covariance([1.0, 2.0, 3.0], [4.0, 5.0, 6.0]))
print(statistics.covariance([1.0, 2.0], [2.0, 4.0]))
print(statistics.covariance([1e50, 1.0, -1e50], [1e50, 1.0, -1e50]))

print(statistics.correlation(x, x))
print(statistics.correlation(x, y))
print(statistics.correlation([1.0, 2.0, 3.0], [1.0, 2.0, 4.0]))
print(statistics.correlation([1.0, 2.0, 2.0, 3.0],
                             [4.0, 1.0, 2.0, 3.0], method="ranked"))
print(statistics.correlation([1.0, 2.0, 3.0, 4.0],
                             [1.0, 2.0, 3.0, 4.0], method="ranked"))
print(statistics.correlation([1e50, 1.0, -1e50], [1e50, 1.0, -1e50]))

r = statistics.linear_regression(x, y)
print(r)
print(r.slope, r.intercept)
r2 = statistics.linear_regression([1.0, 2.0, 3.0], [2.0, 4.0, 6.0],
                                  proportional=True)
print(r2)
r3 = statistics.linear_regression([1.0, 2.0, 3.0], [2.0, 4.0, 5.0])
print(r3)
print(r3.slope, r3.intercept)
r4 = statistics.linear_regression([1.0, 2.0], [3.0, 5.0])
print(r4)

# Error cases
try:
    statistics.covariance([1.0], [1.0, 2.0])
except ValueError:
    print("cov-mismatch")
try:
    statistics.covariance([1.0], [2.0])
except ValueError:
    print("cov-few")
try:
    statistics.correlation([1.0], [1.0, 2.0])
except ValueError:
    print("cor-mismatch")
try:
    statistics.correlation([1.0], [2.0])
except ValueError:
    print("cor-few")
try:
    statistics.correlation([1.0, 1.0, 1.0], [1.0, 2.0, 3.0])
except ValueError as e:
    print("cor-constant", type(e).__name__)
try:
    statistics.correlation([1.0, 2.0], [1.0, 2.0], method="weird")
except ValueError as e:
    print("cor-method", type(e).__name__)
try:
    statistics.linear_regression([1.0], [1.0, 2.0])
except ValueError:
    print("lr-mismatch")
try:
    statistics.linear_regression([1.0], [2.0])
except ValueError:
    print("lr-few")
try:
    statistics.linear_regression([1.0, 1.0, 1.0], [1.0, 2.0, 3.0])
except ValueError as e:
    print("lr-constant", type(e).__name__)

# -- Edge cases --

# Optional-mean sentinel/special values/boundary semantics
#
# Coverage: explicit mu/xbar 0.0 must count as "mean given" (not confused with omitted None),
# geometric_mean inf/nan, harmonic_mean nan, median_grouped non-integer
# group intervals, quantiles interpolation on both sides, 0 values in mode/multimode.
import statistics
from math import inf, nan

print(statistics.pvariance([1.0, 2.0, 3.0], 0.0))
print(statistics.variance([1.0, 2.0, 3.0], 0.0))
print(statistics.pstdev([1.0, 2.0, 3.0], 0.0))
print(statistics.stdev([1.0, 2.0, 3.0], 0.0))
print(statistics.pvariance([1.0, 2.0, 3.0], mu=0.0))

print(statistics.mean([1.0, inf]))
print(statistics.mean([1.0, -inf]))
print(statistics.mean([inf, -inf]))
print(statistics.mean([1.0, nan]))
print(statistics.fmean([1.0, inf]))
print(statistics.fmean([1.0, -inf]))
print(statistics.fmean([1.0, nan]))
try:
    statistics.fmean([inf, -inf])
except ValueError:
    print("fmean-mixed")

print(statistics.geometric_mean([1.0, inf]))
print(statistics.geometric_mean([0.0, inf]))
print(statistics.geometric_mean([1.0, nan]))
print(statistics.harmonic_mean([1.0, inf]))
print(statistics.harmonic_mean([1.0, nan]))

print(statistics.median_grouped([1.0, 2.0, 2.0, 3.0, 4.0], 0.5))
print(statistics.quantiles([1.0, 2.0, 3.0], n=2, method="inclusive"))
print(statistics.quantiles([1.0, 2.0, 3.0], n=2, method="exclusive"))
print(statistics.mode([0, 0, 1]))
print(statistics.multimode([0, 0, 1, 1]))

# --- expect ---
# 2.5
# 2.5
# 2.625
# 0.3333333333333333
# 1.0
# 0.19999999999999998
# 0.3333333333333333
# 1.0
# 4.0
# 2.5
# 3.0
# 4.0
# 5.0
# 2.0
# 3.0
# 3.0
# 3.0
# 2.8333333333333335
# 2.5
# 2.0
# 3.0
# 5.0
# mean empty-error
# fmean empty-error
# median empty-error
# median_low empty-error
# median_high empty-error
# median_grouped empty-error
# mode empty-error
# 3
# 3
# 1
# 5
# -1
# 7
# [3]
# [3, 1]
# [3, 1, 2]
# [1, 2, 3]
# [5]
# []
# [-2, -1]
# mode-empty StatisticsError
# 1.25
# 1.6666666666666667
# 1.118033988749895
# 1.2909944487358056
# 1.25
# 1.6666666666666667
# 1.25
# 1.6666666666666667
# 2.5
# 1.3720238095238095
# 0.0
# 0.0
# 1.0810874155219827
# 0.986893273527251
# 1.0000000000000002e+100
# 6.666666666666668e+99
# 0.009999999999999998
# 0.006666666666666665
# pvariance-empty
# pstdev-empty
# variance-empty
# variance-single
# stdev-empty
# stdev-single
# 4.0
# 36.000000000000014
# 0.0
# 2.0
# 1.0
# 47.99999999999999
# 1.92
# 5.0
# 0.0
# 0.0
# 3.333333333333333
# [1.25, 2.5, 3.75]
# [1.75, 2.5, 3.25]
# [3.0]
# [1.8, 2.6, 3.4, 4.2]
# [0.75, 1.5, 2.25]
# [1.2, 1.4, 1.6, 1.8]
# [7.0, 7.0]
# []
# [2.75, 5.5, 8.25]
# [1.1, 2.2, 3.3, 4.4, 5.5, 6.6, 7.7, 8.8, 9.9]
# geometric-empty
# geometric-negative
# harmonic-empty
# harmonic-negative
# quantiles-empty
# quantiles-n0
# quantiles-method ValueError
# 0.75
# 1.5
# 1.0
# 1.0
# 1.0000000000000002e+100
# 1.0
# 0.31622776601683794
# 0.9819805060619656
# -0.31622776601683794
# 1.0
# 1.0
# LinearRegression(slope=0.1, intercept=1.5)
# 0.1 1.5
# LinearRegression(slope=2.0, intercept=0.0)
# LinearRegression(slope=1.5, intercept=0.6666666666666665)
# 1.5 0.6666666666666665
# LinearRegression(slope=2.0, intercept=1.0)
# cov-mismatch
# cov-few
# cor-mismatch
# cor-few
# cor-constant StatisticsError
# cor-method ValueError
# lr-mismatch
# lr-few
# lr-constant StatisticsError
# 4.666666666666667
# 7.0
# 2.160246899469287
# 2.6457513110645907
# 4.666666666666667
# inf
# -inf
# nan
# nan
# inf
# -inf
# nan
# fmean-mixed
# inf
# nan
# nan
# 2.0
# nan
# 2.125
# [2.0]
# [2.0]
# 0
# [0, 1]
