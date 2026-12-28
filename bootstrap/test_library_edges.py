"""Compare library edge behavior to the host CPython 3.14 modules."""
import bisect
import calendar
import heapq
import itertools
import math
from pathlib import Path
import runpy
import statistics
import unittest


LIB = Path(__file__).resolve().parents[1] / "stdlib"


def outcome(fn, *args):
    try:
        return fn(*args)
    except (ValueError, IndexError, OverflowError) as exc:
        return type(exc).__name__, str(exc)


class LibraryEdges(unittest.TestCase):
    def test_finite_extremes(self):
        local = runpy.run_path(str(LIB / "statistics.py"))
        for values in ([0.0, 0.0], [1e-200, -1e-200], [5e-324, -5e-324],
                       [1e200, -1e200], [1e308, 1e308], [1e154, -1e154],
                       [1e308, 1e308, -1e308, -1e308, 1.0],
                       [1e308, math.nextafter(1e308, 0.0)],
                       [1.7e308, -1.7e308], [1.7e308, 1.7e308, -1.7e308]):
            for fn in (statistics.mean, statistics.pstdev, statistics.stdev,
                       statistics.pvariance, statistics.variance):
                with self.subTest(values=values, fn=fn.__name__):
                    actual = outcome(local[fn.__name__], values)
                    expected = outcome(fn, values)
                    if isinstance(expected, tuple):
                        self.assertEqual(actual, expected)
                    else:
                        self.assertTrue(math.isclose(actual, expected, rel_tol=2e-15),
                                        (actual, expected))

    def test_given_center(self):
        local = runpy.run_path(str(LIB / "statistics.py"))
        for x in (1e-200, 1e200):
            self.assertEqual(local["pstdev"]([x, x], 0.0), x)
            self.assertEqual(local["stdev"]([x, x], x), 0.0)

    def test_utc_components(self):
        convert = runpy.run_path(str(LIB / "calendar.py"))["timegm"]
        for y, m, d in itertools.product((0, 1, 2024, 9999, 10000), (0, 1, 12, 13), (0, 32)):
            tm = (y, m, d, 24, 60, 60)
            self.assertEqual(outcome(convert, tm), outcome(calendar.timegm, tm), tm)
        self.assertEqual(outcome(convert, (1, 2)), outcome(calendar.timegm, (1, 2)))

    def test_bisect_probe_bounds(self):
        local = runpy.run_path(str(LIB / "bisect.py"))
        for fn in (bisect.bisect_left, bisect.bisect_right):
            for x, lo, hi in itertools.product(range(5), range(-1, 5), range(-2, 7)):
                args = ([1, 3], x, lo, hi)
                self.assertEqual(outcome(local[fn.__name__], *args), outcome(fn, *args), args)

    def test_merge_call_order_and_ties(self):
        merge = runpy.run_path(str(LIB / "heapq.py"))["merge"]

        def trace(fn, streams, reverse):
            calls = []

            def key(x):
                calls.append(x)
                return x // 10

            return list(fn(*streams, key=key, reverse=reverse)), calls

        for streams in ([], [[], []], [[], [1, 2]], [[1, 2, 3], [10, 11]],
                        [[1, 10, 20], [], [2, 11, 21], [3, 12, 22]]):
            for reverse in (False, True):
                inputs = [sorted(s, reverse=reverse) for s in streams]
                self.assertEqual(trace(merge, inputs, reverse), trace(heapq.merge, inputs, reverse))
