# native_sigs_time_e2e.py -- declarative native signatures (stdlib/sigs/<module>.pysig) end-to-end
#
# End-to-end behavior of moving signatures from C++ hardcoding into data: module time signatures now come from
# stdlib/sigs/time.pysig (the time branch in src/typecheck/builtin_sigs.cpp is removed),
# including plain functions, optional params with defaults, tuple[int, ...] return types, varargs, and
# from-import native name resolution (native_fn in lower/import.cpp goes through the declaration table).

import time
from time import monotonic, perf_counter, sleep

print("time_positive", time.time() > 0)
print("monotonic_positive", time.monotonic() > 0)
print("perf_positive", time.perf_counter() > 0)

# Declared param type (secs: float) must really coerce: passing int 0 must still sleep.
t0 = time.monotonic()
sleep(0)
sleep(0.01)
print("sleep_waited", time.monotonic() - t0 >= 0.005)

# from-import yields the same native entry (native_fn reverse lookup)
x = time.perf_counter()
print("from_import_positive", x > 0 and monotonic() > 0 and perf_counter() > 0)

# Declared default (secs: float = -1e300 = current time): no-arg call must work.
now_l = time.localtime()
now_g = time.gmtime()
print("localtime_len", len(now_l) == 9)
print("gmtime_len", len(now_g) == 9)
# Declared tuple[int, ...] return type
print("gmtime_epoch", time.gmtime(0)[:6] == (1970, 1, 1, 0, 0, 0))

# Declarative constants (.pysig const -> builtin_value generic hook, zero C++)
print("clock_realtime", time.CLOCK_REALTIME)
print("clock_monotonic", time.CLOCK_MONOTONIC)

# Varargs declaration (*args: unknown) + hand-assembled lowering path
print("strftime", time.strftime("%Y-%m-%d", (2000, 1, 2, 3, 4, 5, 0, 0, 0)))
print("mktime_positive", time.mktime((2000, 1, 1, 0, 0, 0, 0, 0, 0)) > 0)

# --- expect ---
# time_positive True
# monotonic_positive True
# perf_positive True
# sleep_waited True
# from_import_positive True
# localtime_len True
# gmtime_len True
# gmtime_epoch True
# clock_realtime 0
# clock_monotonic 1
# strftime 2000-01-02
# mktime_positive True
