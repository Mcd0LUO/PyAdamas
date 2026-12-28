"""Statistical functions for the pyadamas standard library subset.

Covers the tractable core of CPython 3.14 statistics: central tendency (mean,
fmean with weights=, geometric_mean, harmonic_mean, median, median_low,
median_high, median_grouped, mode, multimode), spread (pvariance, variance,
pstdev, stdev, each taking an optional mu/xbar), quantiles (inclusive and
exclusive, n quantiles) and bivariate relations (covariance, correlation with
linear and ranked methods, linear_regression). All errors are raised as
StatisticsError(ValueError).

Float accuracy matters here: CPython keeps exact rational intermediates
(Fraction) and rounds only the final division, while pyadamas has no big
integers or Fraction, so this module uses float plus math.fsum. fsum rounds a
sum correctly, but "sum then divide" can still differ from "exact sum, round
once" by 1 ulp, and the variance family adds the second-order error of a mean
that was already rounded. The differences pinned by tests/run/stdlib_statistics_compare.py
are:
- mean([0.1, 0.2, 0.3]) returns 0.19999999999999998 (fsum rounds the sum to 0.6
  before dividing) where CPython returns 0.2 from the exact sum: classic double
  rounding that fsum cannot remove without an exact rational sum.
- pvariance([1e50, 1, -1e50]) returns 6.666666666666668e+99 against CPython's
  6.666666666666667e+99 (1 ulp); variance of the same data matches bit for bit.
- variance([0.1, 0.2, 0.3]) and pvariance of the same data match CPython bit
  for bit (measured).
- harmonic_mean([40, 60]) returns 47.99999999999999 against CPython's 48.0:
  CPython sums exact 1/x while this module fsums the already rounded 1/x.
- mean/fmean of [1e50, 1, -1e50] are 1/3 in both, thanks to fsum's correct
  rounding.
- median_grouped interpolates with the same formula and operation order as
  CPython in double precision, and quantiles matches bit for bit because
  CPython also interpolates in double.
- geometric_mean uses fsum(log) + exp like CPython 3.14 and matches bit for
  bit, including its explicit inf/nan branches (math.fsum([0.0, inf]) is nan
  in pa, so inf is detected first).

Type differences from CPython:
- mean: CPython returns int when all data is int and the sum divides exactly;
  the signature here is list[float] -> float, so it always returns float (2.0,
  not 2).
- median/median_low/median_high return float for odd-length int data (3.0, not
  3), pvariance/pstdev of a single point return 0.0 instead of int 0, and
  harmonic_mean on a zero datum returns 0.0 instead of int 0.
- mode/multimode only accept list[int]: pa's list[object] has known defects for
  float elements (they print as their int bit pattern) and string lists cannot
  round-trip safely, so CPython's general hashable-sequence surface is not
  supported.
- linear_regression returns the LinearRegression class (slope/intercept fields
  and a CPython-compatible repr) rather than a namedtuple, so tuple unpacking
  and indexing are unsupported (unpacking a pa user class through __iter__
  segfaults; recorded separately).
- fmean's weights= takes a list or a tuple; any other type raises TypeError.
"""

import math


class StatisticsError(ValueError):
    pass


class LinearRegression:
    """Return value of linear_regression: the slope and intercept fields."""

    slope: float
    intercept: float

    def __init__(self, slope: float, intercept: float) -> None:
        self.slope = slope
        self.intercept = intercept

    def __repr__(self) -> str:
        return ("LinearRegression(slope=" + str(self.slope)
                + ", intercept=" + str(self.intercept) + ")")


# -- internal helpers -------------------------------------------------

def _fmean(data: list[float]) -> float:
    n = len(data)
    if n < 1:
        raise StatisticsError("mean requires at least one data point")
    pos_inf = False
    neg_inf = False
    has_nan = False
    for v in data:
        if math.isnan(v):
            has_nan = True
        elif math.isinf(v):
            if v > 0.0:
                pos_inf = True
            else:
                neg_inf = True
    if has_nan:
        return math.nan
    if pos_inf and neg_inf:
        raise ValueError("-inf + inf in fsum")
    if pos_inf:
        return math.inf
    if neg_inf:
        return -math.inf
    return math.fsum(data) / n


def _spread(data: list[float], mu: object, divisor: int, root: bool) -> float:
    """Scale before subtracting or squaring; undo scaling after division/root."""
    peak = 0.0
    special = 0.0
    has_special = False
    for v in data:
        if not math.isfinite(v):
            has_special = True
            if mu is None:
                special += v
            else:
                d = v - float(mu)
                special += d * d
        elif abs(v) > peak:
            peak = abs(v)
    if mu is not None and not math.isfinite(float(mu)) and not has_special:
        has_special = True
        special = float(mu) * float(mu)
    if has_special:
        if root:
            raise ValueError("inf or nan encountered in data")
        return special

    if mu is not None and abs(float(mu)) > peak:
        peak = abs(float(mu))
    # Binary factors preserve significands and leave room for a list-length sum.
    scale = 1.0
    if peak > 1e140:
        scale = math.pow(2.0, 576.0)
    elif peak > 0.0 and peak < 1e-130:
        scale = math.pow(2.0, -576.0)
    origin = 0.0
    if mu is not None:
        center = float(mu) / scale
    elif scale == 1.0:
        center = math.fsum(data) / len(data)
    else:
        # Shift first so even adjacent large floats retain their spread.
        origin = data[0] / scale
        offsets: list[float] = []
        for v in data:
            offsets.append(v / scale - origin)
        center = math.fsum(offsets) / len(data)
    squares: list[float] = []
    for v in data:
        d = (v / scale - origin) - center
        squares.append(d * d)
    result = math.fsum(squares) / divisor
    if root:
        result = math.sqrt(result) * scale
    else:
        result = result * scale * scale
    if math.isinf(result):
        raise OverflowError("integer division result too large for a float")
    return result


def _sqrtprod(x: float, y: float) -> float:
    """Return sqrt(x*y) with overflow/underflow scaling.

    Follows CPython's _sqrtprod.
    """
    h = math.sqrt(x * y)
    if not math.isfinite(h):
        if math.isinf(h) and not math.isinf(x) and not math.isinf(y):
            scale = math.pow(2.0, -512.0)
            return _sqrtprod(scale * x, scale * y) / scale
        return h
    if h == 0.0:
        if x != 0.0 and y != 0.0:
            scale = math.pow(2.0, 537.0)
            return _sqrtprod(scale * x, scale * y) / scale
        return h
    d = x * y - h * h
    return h + d / (2.0 * h)


def _rank(data: list[float], start: float) -> list[float]:
    """Average tied ranks (CPython _rank with ties='average').

    The earlier implementation compared every pair in O(n^2); this one runs two
    binary searches against a sorted copy, O(n log n). The comparison rules are
    unchanged (< and == keep the input order) and so is the average-rank
    formula.
    """
    n = len(data)
    s = sorted(data)
    out: list[float] = []
    for i in range(n):
        v = data[i]
        # First position >= v: the number of elements smaller than v
        lo: int = 0
        hi: int = n
        while lo < hi:
            mid: int = (lo + hi) // 2
            if s[mid] < v:
                lo = mid + 1
            else:
                hi = mid
        less: int = lo
        # First position > v: less + equal
        lo = less
        hi = n
        while lo < hi:
            mid = (lo + hi) // 2
            if v < s[mid]:
                hi = mid
            else:
                lo = mid + 1
        equal: int = lo - less
        rank: float = start - 1.0 + less + (equal + 1.0) / 2.0
        out.append(rank)
    return out


# -- central tendency --------------------------------------------------

def mean(data: list[float]) -> float:
    """Arithmetic mean (float result; accuracy is in the module notes).

    Special values follow CPython: nan propagates, a lone +inf/-inf returns
    that infinity, and both together return nan (CPython's mean uses an exact
    sum, while fmean raises ValueError from fsum, so the two are implemented
    apart).
    """
    n = len(data)
    if n < 1:
        raise StatisticsError("mean requires at least one data point")
    pos_inf = False
    neg_inf = False
    has_nan = False
    peak = 0.0
    for v in data:
        if math.isnan(v):
            has_nan = True
        elif math.isinf(v):
            if v > 0.0:
                pos_inf = True
            else:
                neg_inf = True
        elif abs(v) > peak:
            peak = abs(v)
    if has_nan:
        return math.nan
    if pos_inf and neg_inf:
        return math.nan
    if pos_inf:
        return math.inf
    if neg_inf:
        return -math.inf
    if peak > 1e308 / n:
        # Keep the intermediate sum finite without rounding each term by n.
        scale = 1.0
        while scale < n:
            scale *= 2.0
        scaled: list[float] = []
        for v in data:
            scaled.append(v / scale)
        avg = math.fsum(scaled) / (n / scale)
        if avg > peak:
            return peak
        if avg < -peak:
            return -peak
        return avg
    return math.fsum(data) / n


def fmean(data: list[float], weights: object = None) -> float:
    """Fast floating-point mean.

    With weights given this is the weighted mean (CPython 3.14).
    """
    if weights is None:
        return _fmean(data)
    ws: list[float] = []
    if isinstance(weights, list):
        wl: list = weights
        i0: int = 0
        while i0 < len(wl):
            ws.append(float(wl[i0]))
            i0 += 1
    elif isinstance(weights, tuple):
        wt: tuple = weights
        i1: int = 0
        while i1 < len(wt):
            ws.append(float(wt[i1]))
            i1 += 1
    else:
        raise TypeError("weights must be a sequence")
    if len(ws) != len(data):
        raise StatisticsError("data and weights must be the same length")
    sw: float = math.fsum(ws)
    if sw == 0.0:
        raise StatisticsError("sum of weights must be non-zero")
    prods: list[float] = []
    i: int = 0
    while i < len(data):
        prods.append(data[i] * ws[i])
        i += 1
    return math.fsum(prods) / sw


def geometric_mean(data: list[float]) -> float:
    """Geometric mean.

    Zero is allowed and yields 0.0, negatives raise StatisticsError, and
    nan/inf propagate.
    """
    n = 0
    found_zero = False
    found_nan = False
    found_inf = False
    logs: list[float] = []
    for v in data:
        n += 1
        if math.isnan(v):
            found_nan = True
        elif math.isinf(v):
            if v > 0.0:
                found_inf = True
            else:
                raise StatisticsError("No negative inputs allowed")
        elif v > 0.0:
            logs.append(math.log(v))
        elif v == 0.0:
            found_zero = True
        else:
            raise StatisticsError("No negative inputs allowed")
    if n < 1:
        raise StatisticsError("Must have a non-empty dataset")
    if found_nan:
        return math.nan
    if found_inf:
        if found_zero:
            return math.nan
        return math.inf
    total = math.fsum(logs)
    if math.isnan(total):
        return math.nan
    if found_zero:
        return 0.0
    return math.exp(total / n)


def harmonic_mean(data: list[float]) -> float:
    """Harmonic mean.

    Zero is allowed and makes the whole result 0.0; negatives raise
    StatisticsError.
    """
    n = len(data)
    if n < 1:
        raise StatisticsError("harmonic_mean requires at least one data point")
    if n == 1:
        x = data[0]
        if x < 0.0:
            raise StatisticsError("harmonic mean does not support negative values")
        return x
    inv: list[float] = []
    for v in data:
        if v < 0.0:
            raise StatisticsError("harmonic mean does not support negative values")
        if v == 0.0:
            return 0.0
        inv.append(1.0 / v)
    total = math.fsum(inv)
    if total <= 0.0:
        raise StatisticsError("Weighted sum must be positive")
    return float(n) / total


def _sorted(data: list[float]) -> list[float]:
    if len(data) < 1:
        raise StatisticsError("no median for empty data")
    return sorted(data)


def median(data: list[float]) -> float:
    xs = _sorted(data)
    n = len(xs)
    mid = n // 2
    if n % 2 == 1:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def median_low(data: list[float]) -> float:
    xs = _sorted(data)
    return xs[(len(xs) - 1) // 2]


def median_high(data: list[float]) -> float:
    xs = _sorted(data)
    return xs[len(xs) // 2]


def median_grouped(data: list[float], interval: float = 1.0) -> float:
    """Median of grouped data; interval is the class width, 1.0 by default."""
    xs = sorted(data)
    n = len(xs)
    if n == 0:
        raise StatisticsError("no median for empty data")
    x = xs[n // 2]
    iv = float(interval)
    xf = float(x)
    i = 0
    while i < n and xs[i] < x:
        i += 1
    j = i
    while j < n and xs[j] == x:
        j += 1
    L = xf - iv / 2.0
    cf = i
    f = j - i
    return L + iv * (n / 2.0 - cf) / f


def mode(data: list[int]) -> int:
    """The most common value; a tie goes to the value seen first (3.14)."""
    n = len(data)
    if n == 0:
        raise StatisticsError("no mode for empty data")
    best = data[0]
    best_count = 0
    for v in data:
        c = 0
        for w in data:
            if w == v:
                c += 1
        if c > best_count:
            best = v
            best_count = c
    return best


def multimode(data: list[int]) -> list[int]:
    """All modes in order of first appearance.

    Empty data returns an empty list.
    """
    n = len(data)
    out: list[int] = []
    if n == 0:
        return out
    values: list[int] = []
    counts: list[int] = []
    for v in data:
        k = 0
        found = -1
        while k < len(values):
            if values[k] == v:
                found = k
                break
            k += 1
        if found < 0:
            values.append(v)
            counts.append(1)
        else:
            counts[found] = counts[found] + 1
    best = 0
    for c in counts:
        if c > best:
            best = c
    k = 0
    while k < len(values):
        if counts[k] == best:
            out.append(values[k])
        k += 1
    return out


# -- spread ------------------------------------------------------------

def pvariance(data: list[float], mu: object = None) -> float:
    """Population variance.

    The optional mu argument avoids recomputing the mean.
    """
    n = len(data)
    if n < 1:
        raise StatisticsError("pvariance requires at least one data point")
    return _spread(data, mu, n, False)


def variance(data: list[float], xbar: object = None) -> float:
    """Sample variance (n-1 degrees of freedom).

    The optional xbar argument is the known mean.
    """
    n = len(data)
    if n < 2:
        raise StatisticsError("variance requires at least two data points")
    return _spread(data, xbar, n - 1, False)


def pstdev(data: list[float], mu: object = None) -> float:
    if len(data) < 1:
        raise StatisticsError("pstdev requires at least one data point")
    return _spread(data, mu, len(data), True)


def stdev(data: list[float], xbar: object = None) -> float:
    if len(data) < 2:
        raise StatisticsError("stdev requires at least two data points")
    return _spread(data, xbar, len(data) - 1, True)


# -- quantiles ---------------------------------------------------------

def quantiles(data: list[float], n: int = 4,
              method: str = "exclusive") -> list[float]:
    """Split the data into n equal-probability intervals.

    Returns n-1 cut points. method="exclusive" (the default, sample quantiles)
    or "inclusive" (population quantiles), using the same formulas as CPython
    3.14 (exclusive clamps j to 1..ld-1). A single data point yields n-1 copies
    of it; empty data raises StatisticsError and an unknown method raises
    ValueError, both as in CPython 3.14.
    """
    if n < 1:
        raise StatisticsError("n must be at least 1")
    xs = sorted(data)
    ld = len(xs)
    if ld < 2:
        if ld == 1:
            out1: list[float] = []
            i = 0
            while i < n - 1:
                out1.append(xs[0])
                i += 1
            return out1
        raise StatisticsError("must have at least one data point")
    if method == "inclusive":
        m = ld - 1
        out: list[float] = []
        i = 1
        while i < n:
            j = i * m // n
            delta = i * m - j * n
            out.append((xs[j] * (n - delta) + xs[j + 1] * delta) / n)
            i += 1
        return out
    if method == "exclusive":
        m = ld + 1
        out2: list[float] = []
        i = 1
        while i < n:
            j = i * m // n
            if j < 1:
                j = 1
            if j > ld - 1:
                j = ld - 1
            delta = i * m - j * n
            out2.append((xs[j - 1] * (n - delta) + xs[j] * delta) / n)
            i += 1
        return out2
    raise ValueError("Unknown method: '" + method + "'")


# -- bivariate relations -----------------------------------------------

def covariance(x: list[float], y: list[float]) -> float:
    n = len(x)
    if len(y) != n:
        raise StatisticsError(
            "covariance requires that both inputs have same number of data points")
    if n < 2:
        raise StatisticsError("covariance requires at least two data points")
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    prods: list[float] = []
    for i in range(n):
        prods.append((x[i] - xbar) * (y[i] - ybar))
    return math.fsum(prods) / (n - 1)


def _pearson(x: list[float], y: list[float]) -> float:
    n = len(x)
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    xs: list[float] = []
    ys: list[float] = []
    for v in x:
        xs.append(v - xbar)
    for v in y:
        ys.append(v - ybar)
    sxy = math.fsum([xs[i] * ys[i] for i in range(n)])
    sxx = math.fsum([xs[i] * xs[i] for i in range(n)])
    syy = math.fsum([ys[i] * ys[i] for i in range(n)])
    den = _sqrtprod(sxx, syy)
    if den == 0.0:
        raise StatisticsError("at least one of the inputs is constant")
    return sxy / den


def _spearman(x: list[float], y: list[float]) -> float:
    n = len(x)
    start = (n - 1) / -2.0
    xs = _rank(x, start)
    ys = _rank(y, start)
    sxy = math.fsum([xs[i] * ys[i] for i in range(n)])
    sxx = math.fsum([xs[i] * xs[i] for i in range(n)])
    syy = math.fsum([ys[i] * ys[i] for i in range(n)])
    den = _sqrtprod(sxx, syy)
    if den == 0.0:
        raise StatisticsError("at least one of the inputs is constant")
    return sxy / den


def correlation(x: list[float], y: list[float], *,
                method: str = "linear") -> float:
    """Correlation coefficient.

    Pearson for method="linear", Spearman for method="ranked".
    """
    n = len(x)
    if len(y) != n:
        raise StatisticsError(
            "correlation requires that both inputs have same number of data points")
    if n < 2:
        raise StatisticsError("correlation requires at least two data points")
    if method == "linear":
        return _pearson(x, y)
    if method == "ranked":
        return _spearman(x, y)
    raise ValueError("Unknown method: '" + method + "'")


def linear_regression(x: list[float], y: list[float], *,
                      proportional: bool = False) -> LinearRegression:
    """Least-squares line y = slope*x + intercept."""
    n = len(x)
    if len(y) != n:
        raise StatisticsError(
            "linear regression requires that both inputs have same number of data points")
    if n < 2:
        raise StatisticsError("linear regression requires at least two data points")
    if proportional:
        sxy = math.fsum([x[i] * y[i] for i in range(n)]) + 0.0
        sxx = math.fsum([x[i] * x[i] for i in range(n)])
        if sxx == 0.0:
            raise StatisticsError("x is constant")
        return LinearRegression(sxy / sxx, 0.0)
    xbar = math.fsum(x) / n
    ybar = math.fsum(y) / n
    dx: list[float] = []
    dy: list[float] = []
    for v in x:
        dx.append(v - xbar)
    for v in y:
        dy.append(v - ybar)
    sxy = math.fsum([dx[i] * dy[i] for i in range(n)]) + 0.0
    sxx = math.fsum([dx[i] * dx[i] for i in range(n)])
    if sxx == 0.0:
        raise StatisticsError("x is constant")
    slope = sxy / sxx
    intercept = ybar - slope * xbar
    return LinearRegression(slope, intercept)
