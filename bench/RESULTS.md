# Built-in function benchmark results (PyAdamas)

Generated: 2026-12-11 13:28

Environment: Linux-7.0.0-44-generic-x86_64-with-glibc2.43, CPU not identified; pyadamas 0.952.

This table no longer compares with CPython: it tracks only PyAdamas absolute time. N is the fixed value in `N_TABLE` (calibrated to about 0.25 s on PyAdamas); use ns/op for cross-version comparison (`bench/cmp_bench.py` normalizes by ns/op).
Startup overhead baseline: pyadamas 1.17 ms. The "net" time and ns/op in the table already subtract it; each value is the minimum of 3 runs.
Each case is pinned to a dedicated CPU and executed 16-way parallel (short processes migrate without pinning, inflating times).

| Case | Built-in | Description | N | pyadamas (ms) | net ns/op | linear |
|---|---|---|---|---|---|---|
| `01_print_int` | `print` | throughput of printing integers (writes to /dev/null) | 6087188 | 251.519 | 41.13 | yes |
| `02_print_str` | `print` | throughput of printing strings | 8569533 | 247.456 | 28.74 | yes |
| `03_len` | `len` | len(string), indexed to vary the element and avoid constant folding | 99623576 | 244.243 | 2.44 | yes |
| `04_int` | `int` | int(string) parsing | 17115942 | 249.675 | 14.52 | yes |
| `05_float` | `float` | float(string) parsing | 14689075 | 249.561 | 16.91 | yes |
| `06_str` | `str` | str(integer) conversion (uses len to measure result length) | 7050608 | 238.822 | 33.71 | yes |
| `07_bool` | `bool` | bool(integer) | 81160863 | 246.702 | 3.03 | yes |
| `08_range` | `range` | range iteration | 490642257 | 244.465 | 0.50 | yes |
| `09_next` | `next` | next(generator): source is a list, to avoid counting range materialization overhead | 5479984 | 243.206 | 44.17 | yes |
| `10_abs` | `abs` | abs(integer) | 48909124 | 247.928 | 5.05 | yes |
| `11_min` | `min` | min(list): modifies elements each iteration so LICM cannot hoist it | 8198492 | 246.386 | 29.91 | yes |
| `12_max` | `max` | max(list) | 8168145 | 245.416 | 29.90 | yes |
| `13_sum` | `sum` | sum(list) | 16039572 | 248.319 | 15.41 | yes |
| `14_pow` | `pow` | pow(x, 2) | 59600224 | 240.379 | 4.01 | yes |
| `15_any` | `any` | any(list): all-zero table, any scans the whole table | 2536352 | 249.684 | 97.98 | yes |
| `16_all` | `all` | all(list): all-one table, all scans the whole table | 4567443 | 249.235 | 54.31 | yes |
| `17_complex` | `complex` | complex(i, 1) + abs() | 2696739 | 243.576 | 89.89 | yes |
| `18_ord` | `ord` | ord(single character) | 38148971 | 248.750 | 6.49 | yes |
| `19_chr` | `chr` | chr(code point) (uses ord to retrieve length) | 17585016 | 248.346 | 14.06 | yes |
| `20_hex` | `hex` | hex(integer) | 7464401 | 267.532 | 35.68 | yes |
| `21_bin` | `bin` | bin(integer) | 6339833 | 247.925 | 38.92 | yes |
| `22_oct` | `oct` | oct(integer) | 6468809 | 248.248 | 38.20 | yes |
| `23_round` | `round` | round(float) | 16148466 | 215.999 | 13.30 | yes |
| `24_divmod` | `divmod` | divmod(integer, integer) | 8452054 | 241.229 | 28.40 | yes |
| `25_repr` | `repr` | repr(integer) | 7475555 | 251.440 | 33.48 | yes |
| `26_format` | `format` | format(integer, "d") | 6354654 | 245.009 | 38.37 | yes |
| `27_list` | `list` | list(list): shallow copy | 3322306 | 236.221 | 70.75 | yes |
| `28_tuple` | `tuple` | tuple(list): shallow copy | 3218815 | 230.391 | 71.21 | yes |
| `29_dict` | `dict` | dict(keywords): pyadamas supports keyword form only | 1112955 | 247.013 | 220.90 | yes |
| `30_set` | `set` | set(list): deduplicate and build table | 158367 | 249.037 | 1565.17 | yes |
| `31_frozenset` | `frozenset` | frozenset(list): deduplicate and build table | 159984 | 249.276 | 1550.85 | yes |
| `32_sorted` | `sorted` | sorted(list): re-sorts once per iteration | 713997 | 243.604 | 339.55 | yes |
| `33_reversed` | `reversed` | reversed(list): reverses once per iteration (CPython returns an iterator, which can only be consumed) | 568826 | 247.802 | 433.59 | yes |
| `34_enumerate` | `enumerate` | enumerate(list): produces index-value pairs (CPython returns an iterator, which can only be consumed) | 2000000 | 214.563 | 106.70 | yes |
| `35_zip` | `zip` | zip(list, list) (CPython returns an iterator, which can only be consumed) | 1626680 | 235.898 | 144.30 | yes |
| `36_isinstance` | `isinstance` | isinstance(integer, int): static type known -> compile-time folded | 400000000 | 181.104 | 0.45 | yes |
| `37_getattr` | `getattr` | getattr(instance, "field") | 322987944 | 233.478 | 0.72 | yes |
| `38_setattr` | `setattr` | setattr(instance, "field", value) | 220697975 | 239.662 | 1.08 | yes |
| `39_hasattr` | `hasattr` | hasattr(instance, "field"): compile-time folded | 217268660 | 235.419 | 1.08 | yes |
| `40_map` | `map` | map(str, list): desugars to a list comprehension | 100000 | 245.152 | 2439.86 | yes |
| `41_filter` | `filter` | filter(lambda, list): desugars to a list comprehension | 670778 | 244.277 | 362.43 | yes |
| `42_callable` | `callable` | callable(function): compile-time folded | 400000000 | 180.789 | 0.45 | yes |
| `43_issubclass` | `issubclass` | issubclass(class, class): compile-time folded | 400000000 | 181.012 | 0.45 | yes |
| `44_hash` | `hash` | hash(integer): value differs from CPython; speed only | 36311136 | 248.015 | 6.80 | yes |
| `45_type` | `type` | type(x) == int: compile-time folded | 160187421 | 241.885 | 1.50 | yes |
| `46_id` | `id` | id(integer): pyadamas returns a machine word; semantics differ from CPython | 141712193 | 244.190 | 1.71 | yes |
| `47_open` | `open` | open/write/close + open/read/close | 22580 | 246.875 | 10881.73 | yes |
| `48_print_sep` | `print` | print(multiple values, sep=...) | 2806919 | 247.765 | 87.85 | yes |
| `49_genexp_range` | `(generator expression)` | generator expression over range: bounds + counting loop, no materialization (range is 10x N) | 6000000 | 170.705 | 28.26 | yes |
| `50_range_object` | `range_object` | range object as iteration source: lazy, yields one by one | 124588614 | 236.925 | 1.89 | yes |
| `51_len_cjk` | `len_cjk` | len() on non-ASCII strings (code-point semantics, should still be O(1)) | 80000000 | 196.367 | 2.44 | yes |
| `52_index_cjk` | `index_cjk` | sequential indexing of non-ASCII strings (should be linear with a cursor) | 7723161 | 245.444 | 31.63 | yes |
| `53_iter_cjk` | `iter_cjk` | for ch in str (cursor guarantees linearity) | 22461 | 243.734 | 10799.51 | yes |

"linear" is obtained by running pyadamas again with 2N: if the time does not roughly double, the loop body was optimized away (hoisted / constant-folded / dead-code eliminated); the number is then an "optimizer gain", not a "built-in cost".
