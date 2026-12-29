import time

t0 = time.gmtime(0)
print(t0[0], t0[1], t0[2], t0[3], t0[4], t0[5], t0[6], t0[7], t0[8])
t1 = time.gmtime(1234567890)
print(t1[0], t1[1], t1[2], t1[3], t1[4], t1[5], t1[6], t1[7], t1[8])
t2 = time.gmtime(-1)
print(t2[0], t2[1], t2[2], t2[3], t2[4], t2[5], t2[6], t2[7], t2[8])
print(len(time.localtime(0)) == 9, time.localtime(1234567890)[0] == 2009)
p = time.strptime("2024-02-29", "%Y-%m-%d")
print(p[0], p[1], p[2], p[3], p[4], p[5], p[6], p[7], p[8])
q = time.strptime("1970-01-01 00:00:00", "%Y-%m-%d %H:%M:%S")
print(q[0], q[1], q[2], q[3], q[4], q[5], q[6], q[7], q[8])
print(time.strftime("%Y-%m-%d %H:%M:%S", (2024, 2, 29, 12, 34, 56, 3, 60, -1)))
print(time.mktime((2024, 2, 29, 12, 0, 0, 0, 0, -1)) > 0.0)
print(time.time() > 0.0, time.time_ns() > 0)
print(time.monotonic() >= 0.0, time.monotonic_ns() >= 0)
print(time.perf_counter() >= 0.0, time.perf_counter_ns() >= 0)
print(time.process_time() >= 0.0)
time.sleep(0.0)
try:
    time.gmtime(float("nan"))
except ValueError as e:
    print("nan_err", str(e))
try:
    time.gmtime(1e300)
except OverflowError as e:
    print("range_err", str(e))
try:
    time.sleep(-1.0)
except ValueError as e:
    print("sleep_err", str(e))
