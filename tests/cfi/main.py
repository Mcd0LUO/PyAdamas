# CFI end-to-end: generated code must carry .eh_frame unwind rules. Without them libgcc's
# _Unwind_Backtrace stops at the first generated frame (depth 2); with them it can walk through
# level1/2/3, __pa_main, main all the way to libc's startup frame, depth >= 6.
cimport probe


def level3() -> int:
    return probe.probe_depth()


def level2() -> int:
    return level3()


def level1() -> int:
    return level2()


print(level1() >= 6)

# --- expect ---
# True
