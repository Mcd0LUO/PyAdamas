#!/usr/bin/env python3
"""pinbench.py —— 墙钟测量口径 pin-min：绑核 + 交替多轮 + min/median/p10。

为什么需要它
------------
bench/compare 旧口径是「同一种语言连跑 N 次取最小」，但几种语言是分批测的：
某一种语言落在系统干扰窗口里，就会被单边放大。共享机器上一次 ±1.5ms 的抖动
作用在 10ms 级用例上就是 15%，R17 的 nbody「1.22×」正是这么来的（真实
0.93–0.96×）；nqueens/spectral 的轮间漂移能到 30%+。

pin-min 口径固定四件事
----------------------
1. 整个测量固定在同一个**空闲逻辑核**上（taskset -c <cpu>），开始前从 cpuset
   里按 /proc/stat 的忙闲差选核，并在 JSON/MD 里记下核号；
2. 每轮每种语言各跑一次，语言顺序按轮打乱 + 奇数轮反转（ABBA），系统漂移被
   平均到各语言，而不是系统性压在某一种上；
3. 默认 15 轮，报 min（干净样本）与 median/p10（稳定性佐证）；median/min
   越大，这一行越不可信；
4. 记录起止 loadavg、轮数、warmup，一起写进结果，换机器/换时间可复核。

跨语言比较必须同口径：PyAdamas / Go / C++ 的 runner 一律经
taskset 绑同一个核执行。
"""

import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

if os.name != "nt":
    import resource
try:
    import statistics
except ImportError:  # pragma: no cover
    statistics = None

# 单次运行超时（秒）：realistic 用例 PyAdamas ~0.3s、Go 最多 ~0.3s；
# 600s 足够覆盖最慢的用例，同时避免挂死时无限等。
RUN_TIMEOUT = float(os.environ.get("PINBENCH_TIMEOUT", "600"))

# 单线程子进程 wall/CPU 时间比超过它就判「这一趟被调度挂起」并重测。
# 进程启动/动态链接的固有开销约 1.02–1.08，1.15 留足余量。
SCHED_INFLATION = 1.15


class MeasureError(RuntimeError):
    """测量失败（编译产物运行失败 / 输出不稳定 / taskset 不可用）。"""

    def __init__(self, message, lang=None):
        super().__init__(message)
        self.lang = lang


# ---------------------------------------------------------------- 环境探测

def cpuset():
    """当前进程 cpuset 允许的逻辑 CPU 列表（升序）。Windows 取全部逻辑核。"""
    if os.name == "nt":
        return list(range(os.cpu_count() or 1))
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            for line in f:
                if not line.startswith("Cpus_allowed_list:"):
                    continue
                spec = line.split(":", 1)[1].strip()
                out = []
                for part in spec.split(","):
                    if not part:
                        continue
                    if "-" in part:
                        lo, hi = part.split("-", 1)
                        out.extend(range(int(lo), int(hi) + 1))
                    else:
                        out.append(int(part))
                if out:
                    return sorted(out)
    except OSError:
        pass
    return [0]


def loadavg():
    """{"1m","5m","15m"}，不可读时返回空 dict。"""
    try:
        with open("/proc/loadavg", encoding="utf-8") as f:
            parts = f.read().split()
        return {"1m": float(parts[0]), "5m": float(parts[1]), "15m": float(parts[2])}
    except (OSError, ValueError, IndexError):
        return {}


def fmt_loadavg(la):
    """{"1m":1.2,...} -> "1.20/2.34/3.45"（MD/终端可读）。"""
    if not la:
        return "-"
    return "/".join("%.2f" % la.get(k, 0.0) for k in ("1m", "5m", "15m"))


def cpu_freq_khz(cpu):
    """读 scaling_cur_freq（KHz），不可读返回 None。"""
    try:
        with open("/sys/devices/system/cpu/cpu%d/cpufreq/scaling_cur_freq"
                  % int(cpu), encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def cpu_governor(cpu):
    try:
        with open("/sys/devices/system/cpu/cpu%d/cpufreq/scaling_governor"
                  % int(cpu), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def warm_cpu(cpu, ms=200):
    """在测量核上先烧 ms 毫秒，把 cpufreq 拉到高频后再开始计时。

    共享机上空闲核常停在 1.0GHz，短基准（<20ms）的前几轮会跑在低频，
    造成同一二进制「第一轮 18ms、稳定后 8.5ms」的假方差。烧 200ms 后
    governor 稳定在高频，min/median 才可比。用本进程 sched_setaffinity
    实现，不额外起进程。
    """
    if ms <= 0:
        return
    if os.name == "nt":
        _warm_cpu_win(cpu, ms)
        return
    try:
        old = os.sched_getaffinity(0)
        os.sched_setaffinity(0, {int(cpu)})
    except (AttributeError, OSError):
        return
    try:
        end = time.perf_counter() + ms / 1000.0
        while time.perf_counter() < end:
            pass
    finally:
        try:
            os.sched_setaffinity(0, old)
        except OSError:
            pass


def _warm_cpu_win(cpu, ms):
    """Windows 下临时把当前 Python 进程绑到测量核上烧高频，结束后恢复原亲和掩码。"""
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.GetProcessAffinityMask.argtypes = [wintypes.HANDLE,
                                           ctypes.POINTER(ctypes.c_size_t),
                                           ctypes.POINTER(ctypes.c_size_t)]
    k32.GetProcessAffinityMask.restype = wintypes.BOOL
    k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    k32.SetProcessAffinityMask.restype = wintypes.BOOL
    old = ctypes.c_size_t(0)
    sys_mask = ctypes.c_size_t(0)
    if not k32.GetProcessAffinityMask(k32.GetCurrentProcess(), ctypes.byref(old),
                                      ctypes.byref(sys_mask)):
        return
    if not k32.SetProcessAffinityMask(k32.GetCurrentProcess(),
                                      ctypes.c_size_t(1 << int(cpu))):
        return
    try:
        end = time.perf_counter() + ms / 1000.0
        while time.perf_counter() < end:
            pass
    finally:
        k32.SetProcessAffinityMask(k32.GetCurrentProcess(), old)


def _cpu_busy_delta(interval=0.5):
    """两次 /proc/stat 采样之间每个 CPU 的 (忙 tick, 总 tick)。Windows 无 /proc 返回空。"""
    if os.name == "nt":
        time.sleep(min(interval, 0.2))
        return {}
    def snap():
        d = {}
        with open("/proc/stat", encoding="utf-8") as f:
            for line in f:
                if not line.startswith("cpu") or line.startswith("cpu "):
                    continue
                p = line.split()
                try:
                    cpu = int(p[0][3:])
                except ValueError:
                    continue
                vals = [int(x) for x in p[1:9]]
                if len(vals) < 5:
                    continue
                idle = vals[3] + vals[4]  # idle + iowait
                d[cpu] = (sum(vals) - idle, sum(vals))
        return d

    a = snap()
    time.sleep(interval)
    b = snap()
    return {c: (b[c][0] - a[c][0], b[c][1] - a[c][1]) for c in a if c in b}


def _taskset_ok(cpu):
    if os.name == "nt":
        return 0 <= int(cpu) < (os.cpu_count() or 1)
    try:
        return subprocess.run(["taskset", "-c", str(cpu), "true"],
                              capture_output=True).returncode == 0
    except OSError:
        return False


def pick_cpu(preferred=None):
    """选测量用的 CPU：显式指定则校验；否则从 cpuset 里挑采样窗口最闲的核。"""
    allowed = cpuset()
    if preferred not in (None, "", "auto"):
        try:
            cpu = int(preferred)
        except (TypeError, ValueError):
            raise SystemExit("error: --pin-cpu 需要整数 CPU 编号或 auto")
        if cpu not in allowed:
            raise SystemExit("error: CPU %d 不在 cpuset 允许列表 %s 里"
                             % (cpu, _range_str(allowed)))
        if not _taskset_ok(cpu):
            raise SystemExit("error: taskset -c %d 不可用（cpuset 限制？）" % cpu)
        return cpu

    # Windows 无 /proc/stat 逐核负载：固定取允许列表最后一核（避开常被系统占用的低编号核），
    # 或由 --pin-cpu 显式指定。
    if os.name == "nt":
        best = allowed[-1]
        if _taskset_ok(best):
            return best
        raise SystemExit("error: Windows 下无可用绑核 CPU：%s" % allowed)

    busy = {}
    try:
        busy = _cpu_busy_delta()
    except OSError:
        pass

    def util(c):
        b, t = busy.get(c, (0, 1))
        return b * 1000 // max(t, 1)

    # 超线程兄弟的争用会打到自己身上：自身忙 + 兄弟忙算一个分数。
    allowed_set = set(allowed)

    def score(c):
        sib = c + 48 if c + 48 in allowed_set else (c - 48 if c - 48 in allowed_set else None)
        return util(c) * 2 + (util(sib) if sib is not None else 0)

    cands = [c for c in allowed if c in busy] or allowed
    # 同分时取较大的 CPU 编号：abbench 等既有脚本固定用 cpuset 第一核，
    # 避开它可以少一次自相撞的机会（不是语义特判，只是打破平局）。
    best = min(cands, key=lambda c: (score(c), -c))
    if _taskset_ok(best):
        return best
    for c in allowed:
        if _taskset_ok(c):
            return c
    raise SystemExit("error: cpuset 里没有可 taskset 的 CPU：%s" % allowed)


def _range_str(cpus):
    """[24,25,26,30] -> "24-26,30"（人类可读的 cpuset 摘要）。"""
    if not cpus:
        return "-"
    out = []
    start = prev = cpus[0]
    for c in cpus[1:]:
        if c == prev + 1:
            prev = c
            continue
        out.append(str(start) if start == prev else "%d-%d" % (start, prev))
        start = prev = c
    out.append(str(start) if start == prev else "%d-%d" % (start, prev))
    return ",".join(out)


# ---------------------------------------------------------------- 统计口径

def stats(samples):
    """一次测量的统计量（秒）：min / median / p10 / max / mean / n。

    min 是「干净样本」口径；median/min 用来判断抖动。p10 用 nearest-rank
    （第 ceil(0.1*n) 个），n=15 时是第 2 小的样本。
    """
    s = sorted(samples)
    n = len(s)
    if not n:
        return {"n": 0}
    p10_rank = max(1, int((n + 9) // 10))  # ceil(n/10)
    med = s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2.0
    mean = sum(s) / n
    return {
        "n": n,
        "min": s[0],
        "median": med,
        "p10": s[p10_rank - 1],
        "max": s[-1],
        "mean": mean,
    }


def noise_ratio(st):
    """median/min：1.0 表示样本没受干扰；>1.10 该行不可信。"""
    if not st or not st.get("min"):
        return float("inf")
    return st["median"] / st["min"]


# ---------------------------------------------------------------- 测量

def _children_cpu():
    """所有已回收子进程的 CPU 时间（user+sys，秒）。用于诊断 wall 是否被调度污染。"""
    if os.name == "nt":
        return None
    try:
        r = resource.getrusage(resource.RUSAGE_CHILDREN)
        return r.ru_utime + r.ru_stime
    except (AttributeError, OSError):
        return None


def _run_pinned_win(argv, cpu):
    """Windows 原生绑核运行：CreateProcessW(CREATE_SUSPENDED) -> SetProcessAffinityMask
    -> ResumeThread -> WaitForSingleObject，进程 CPU 时间取 GetProcessTimes（user+kernel）。

    不经 taskset 之类中间 wrapper，stdout/stderr 重定向到临时文件避免管道写满死锁。
    返回 (wall 秒, cpu 秒, CompletedProcess(returncode, stdout:str, stderr:str))。
    """
    import ctypes
    import msvcrt
    from ctypes import wintypes

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class STARTUPINFOW(ctypes.Structure):
        _fields_ = [
            ("cb", wintypes.DWORD),
            ("lpReserved", wintypes.LPWSTR),
            ("lpDesktop", wintypes.LPWSTR),
            ("lpTitle", wintypes.LPWSTR),
            ("dwX", wintypes.DWORD), ("dwY", wintypes.DWORD),
            ("dwXSize", wintypes.DWORD), ("dwYSize", wintypes.DWORD),
            ("dwXCountChars", wintypes.DWORD), ("dwYCountChars", wintypes.DWORD),
            ("dwFillAttribute", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
            ("wShowWindow", wintypes.WORD), ("cbReserved2", wintypes.WORD),
            ("lpReserved2", ctypes.POINTER(ctypes.c_ubyte)),
            ("hStdInput", wintypes.HANDLE),
            ("hStdOutput", wintypes.HANDLE),
            ("hStdError", wintypes.HANDLE),
        ]

    class PROCESS_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("hProcess", wintypes.HANDLE), ("hThread", wintypes.HANDLE),
            ("dwProcessId", wintypes.DWORD), ("dwThreadId", wintypes.DWORD),
        ]

    class FILETIME(ctypes.Structure):
        _fields_ = [("dwLow", wintypes.DWORD), ("dwHigh", wintypes.DWORD)]

    k32.CreateProcessW.argtypes = [
        wintypes.LPCWSTR, wintypes.LPWSTR, ctypes.c_void_p, ctypes.c_void_p,
        wintypes.BOOL, wintypes.DWORD, ctypes.c_void_p, wintypes.LPCWSTR,
        ctypes.POINTER(STARTUPINFOW), ctypes.POINTER(PROCESS_INFORMATION)]
    k32.CreateProcessW.restype = wintypes.BOOL
    k32.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    k32.SetHandleInformation.restype = wintypes.BOOL
    k32.SetProcessAffinityMask.argtypes = [wintypes.HANDLE, ctypes.c_size_t]
    k32.SetProcessAffinityMask.restype = wintypes.BOOL
    k32.ResumeThread.argtypes = [wintypes.HANDLE]
    k32.ResumeThread.restype = wintypes.DWORD
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.GetExitCodeProcess.restype = wintypes.BOOL
    k32.GetProcessTimes.argtypes = [
        wintypes.HANDLE, ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME),
        ctypes.POINTER(FILETIME), ctypes.POINTER(FILETIME)]
    k32.GetProcessTimes.restype = wintypes.BOOL
    k32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    STARTF_USESTDHANDLES = 0x100
    HANDLE_FLAG_INHERIT = 0x1
    CREATE_SUSPENDED = 0x4
    CREATE_NO_WINDOW = 0x08000000
    WAIT_OBJECT_0 = 0x0
    WAIT_TIMEOUT = 0x102

    argv = [str(x) for x in argv]
    cmdline = ctypes.create_unicode_buffer(subprocess.list2cmdline(argv))
    app = argv[0]

    with tempfile.TemporaryFile() as out_f, tempfile.TemporaryFile() as err_f:
        h_out = msvcrt.get_osfhandle(out_f.fileno())
        h_err = msvcrt.get_osfhandle(err_f.fileno())
        k32.SetHandleInformation(wintypes.HANDLE(h_out), HANDLE_FLAG_INHERIT,
                                 HANDLE_FLAG_INHERIT)
        k32.SetHandleInformation(wintypes.HANDLE(h_err), HANDLE_FLAG_INHERIT,
                                 HANDLE_FLAG_INHERIT)
        k32.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                    ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                    wintypes.HANDLE]
        k32.CreateFileW.restype = wintypes.HANDLE
        h_in = k32.CreateFileW("NUL", 0x80000000, 3, None, 3, 0, None)
        if not h_in or h_in == wintypes.HANDLE(-1).value:
            h_in = None
        else:
            k32.SetHandleInformation(h_in, HANDLE_FLAG_INHERIT, HANDLE_FLAG_INHERIT)
        si = STARTUPINFOW()
        si.cb = ctypes.sizeof(STARTUPINFOW)
        si.dwFlags = STARTF_USESTDHANDLES
        si.hStdOutput = wintypes.HANDLE(h_out)
        si.hStdError = wintypes.HANDLE(h_err)
        si.hStdInput = h_in if h_in else wintypes.HANDLE(0)
        pi = PROCESS_INFORMATION()
        t0 = time.perf_counter()
        ok = k32.CreateProcessW(app, cmdline, None, None, True,
                                CREATE_SUSPENDED | CREATE_NO_WINDOW, None, None,
                                ctypes.byref(si), ctypes.byref(pi))
        if not ok:
            err = ctypes.get_last_error()
            raise OSError(err, "CreateProcessW failed for %r" % app)
        try:
            if not k32.SetProcessAffinityMask(pi.hProcess,
                                              ctypes.c_size_t(1 << int(cpu))):
                err = ctypes.get_last_error()
                k32.TerminateProcess(pi.hProcess, 1)
                raise OSError(err, "SetProcessAffinityMask failed")
            k32.ResumeThread(pi.hThread)
            k32.CloseHandle(pi.hThread)
            pi.hThread = None
            rc_wait = k32.WaitForSingleObject(
                pi.hProcess, int(RUN_TIMEOUT * 1000))
            t1 = time.perf_counter()
            if rc_wait == WAIT_TIMEOUT:
                k32.TerminateProcess(pi.hProcess, 1)
                k32.WaitForSingleObject(pi.hProcess, 5000)
                raise subprocess.TimeoutExpired(argv, RUN_TIMEOUT)
            if rc_wait != WAIT_OBJECT_0:
                err = ctypes.get_last_error()
                raise OSError(err, "WaitForSingleObject failed")
            code = wintypes.DWORD(0)
            k32.GetExitCodeProcess(pi.hProcess, ctypes.byref(code))
            ft = [FILETIME() for _ in range(4)]
            cpu_t = None
            if k32.GetProcessTimes(pi.hProcess, *[ctypes.byref(x) for x in ft]):
                ktime = (ft[2].dwHigh << 32) | ft[2].dwLow
                utime = (ft[3].dwHigh << 32) | ft[3].dwLow
                cpu_t = (ktime + utime) * 1e-7
            out_f.seek(0)
            err_f.seek(0)
            out_b = out_f.read()
            err_b = err_f.read()
            p = subprocess.CompletedProcess(
                argv, code.value,
                out_b.decode("utf-8", "replace").replace("\r\n", "\n"),
                err_b.decode("utf-8", "replace").replace("\r\n", "\n"))
            rss_kb = None
            try:
                class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                    _fields_ = [
                        ("cb", wintypes.DWORD),
                        ("PageFaultCount", wintypes.DWORD),
                        ("PeakWorkingSetSize", ctypes.c_size_t),
                        ("WorkingSetSize", ctypes.c_size_t),
                        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                        ("PagefileUsage", ctypes.c_size_t),
                        ("PeakPagefileUsage", ctypes.c_size_t),
                    ]
                pmc = PROCESS_MEMORY_COUNTERS()
                pmc.cb = ctypes.sizeof(pmc)
                k32.K32GetProcessMemoryInfo.argtypes = [
                    wintypes.HANDLE, ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                    wintypes.DWORD]
                k32.K32GetProcessMemoryInfo.restype = wintypes.BOOL
                if k32.K32GetProcessMemoryInfo(pi.hProcess, ctypes.byref(pmc), pmc.cb):
                    rss_kb = int(pmc.PeakWorkingSetSize // 1024)
            except (AttributeError, OSError):
                pass
            p.peak_rss_kb = rss_kb
            return t1 - t0, cpu_t, p
        finally:
            if pi.hThread:
                k32.CloseHandle(pi.hThread)
            k32.CloseHandle(pi.hProcess)
            if h_in:
                k32.CloseHandle(h_in)


def _run_pinned(argv, cpu):
    if os.name == "nt":
        return _run_pinned_win(argv, cpu)
    c0 = _children_cpu()
    t0 = time.perf_counter()
    p = subprocess.run(["taskset", "-c", str(cpu)] + list(argv),
                       capture_output=True, text=True, timeout=RUN_TIMEOUT)
    t1 = time.perf_counter()
    c1 = _children_cpu()
    cpu_t = (c1 - c0) if (c0 is not None and c1 is not None) else None
    return t1 - t0, cpu_t, p


def measure_case(name, langs, cpu, rounds=15, warmup=1, seed=0x5EED,
                 max_sched_inflation=SCHED_INFLATION, retries=2):
    """对一个用例的多种语言实现做 pin-min 交替测量。

    langs: {lang: argv}，argv 是完整命令行（可执行文件，或解释器 + 脚本）。返回：
      {"samples": {lang: [秒...]}, "stats": {lang: stats()},
       "cpu_samples": {lang: [...]}, "cpu_stats": {...},
       "outputs": {lang: stdout}, "output_same": bool, "sched_retries": {...}}

    抗调度污染：单线程子进程的 wall 应约等于 CPU 时间（RUSAGE_CHILDREN 差）；
    wall 超过 cpu 的 max_sched_inflation 倍说明这一趟被邻居抢了核，丢弃重测
    （每轮最多重试 retries 次，仍不达标则保留最干净的一趟并记数）。共享机上
    这是 min 可信的关键：不靠运气等安静窗口。
    """
    if rounds < 1:
        raise MeasureError("rounds 必须 >= 1")
    samples = {lang: [] for lang in langs}
    cpu_samples = {lang: [] for lang in langs}
    retried = {lang: 0 for lang in langs}
    outs = {}
    warm_cpu(cpu)  # 先把测量核拉到高频：否则短用例前几轮天然偏慢
    for lang, argv in langs.items():
        for _ in range(max(0, warmup)):
            try:
                _, _, p = _run_pinned(argv, cpu)
            except (OSError, subprocess.SubprocessError) as e:
                raise MeasureError("%s 预热失败：%s" % (lang, e), lang)
            if p.returncode != 0:
                raise MeasureError("%s 预热运行失败 rc=%d：%s"
                                   % (lang, p.returncode,
                                      (p.stdout + p.stderr).strip()[:200]), lang)
        outs[lang] = p.stdout.strip()

    rng = random.Random(zlib.crc32(name.encode("utf-8")) ^ seed)
    base_order = list(langs)
    for r in range(rounds):
        order = base_order[:]
        rng.shuffle(order)
        if r % 2:
            order.reverse()  # 奇数轮反向：ABBA 抵消轮内漂移
        for lang in order:
            best = None  # (wall, cpu)：本轮最干净的一趟
            for attempt in range(retries + 1):
                try:
                    t, cpu_t, p = _run_pinned(langs[lang], cpu)
                except (OSError, subprocess.SubprocessError) as e:
                    raise MeasureError("%s 运行失败：%s" % (lang, e), lang)
                if p.returncode != 0:
                    raise MeasureError("%s 运行失败 rc=%d：%s"
                                       % (lang, p.returncode,
                                          (p.stdout + p.stderr).strip()[:200]), lang)
                if p.stdout.strip() != outs[lang]:
                    raise MeasureError("%s 第 %d 轮输出与预热不一致（结果不稳定）"
                                       % (lang, r + 1), lang)
                if best is None or t < best[0]:
                    best = (t, cpu_t)
                infl = t / cpu_t if (cpu_t and cpu_t > 0) else 1.0
                # Windows GetProcessTimes 的 FILETIME 粒度是系统时钟滴答（约 15.625ms），
                # 短进程的 cpu_t 量化误差可达 1 个滴答；判定上限加一个滴答容差，
                # 避免把正常的启动/退出开销误判为被抢占而反复重测。
                if infl <= max_sched_inflation or (
                        os.name == "nt" and cpu_t is not None
                        and t <= cpu_t * max_sched_inflation + 0.016):
                    break
                if attempt < retries:
                    retried[lang] += 1
            samples[lang].append(best[0])
            if best[1] is not None:
                cpu_samples[lang].append(best[1])

    return {
        "samples": samples,
        "stats": {lang: stats(v) for lang, v in samples.items()},
        # CPU 时间诊断：wall 远大于 cpu 说明样本被调度挂起（共享机噪声），
        # 不影响 min 口径（min 本身就是挑干净样本），但可用于判断表格可信度。
        "cpu_samples": cpu_samples,
        "cpu_stats": {lang: stats(v) for lang, v in cpu_samples.items() if v},
        "sched_retries": retried,
        "outputs": outs,
        "output_same": len(set(outs.values())) == 1,
    }


def measure_simple(argv, repeat):
    """旧口径（不绑核、不分轮）：连跑 repeat 次取最小。保留给 --no-pin 回退。"""
    best = None
    out = ""
    for _ in range(max(1, repeat)):
        t0 = time.perf_counter()
        p = subprocess.run(argv, capture_output=True, text=True)
        t1 = time.perf_counter()
        if p.returncode != 0:
            raise MeasureError("运行失败 rc=%d：%s"
                               % (p.returncode, (p.stdout + p.stderr).strip()[:200]))
        best = t1 - t0 if best is None else min(best, t1 - t0)
        out = p.stdout.strip()
    return best, out


# ---------------------------------------------------------------- 元数据/输出

def start_meta(cpu, rounds, warmup, suite):
    meta = {"mode": "pin-min", "suite": suite, "cpu": cpu,
            "cpu_range": _range_str(cpuset()), "rounds": rounds,
            "warmup": warmup, "loadavg_start": loadavg()}
    if cpu is not None:
        meta["cpu_freq_khz"] = cpu_freq_khz(cpu)
        meta["cpu_governor"] = cpu_governor(cpu)
    return meta


def finish_meta(meta):
    meta["loadavg_end"] = loadavg()
    return meta


def fmt_ms(seconds):
    return "%.2f" % (seconds * 1e3)


def ratio(a, b):
    if not b:
        return float("inf")
    return a / b


def find_go():
    """找 go 可执行文件：优先 $GO_BIN / PATH，其次 Debian 的 /usr/lib/go-*/bin/go。"""
    env = os.environ.get("GO_BIN")
    if env:
        return env
    found = shutil.which("go")
    if found:
        return found
    for cand in sorted(Path("/usr/lib").glob("go-*/bin/go"), reverse=True):
        if os.access(cand, os.X_OK):
            return str(cand)
    return "go"


def write_json(path, payload):
    Path(path).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                          encoding="utf-8")


if __name__ == "__main__":
    # 自检：打印环境探测结果，便于排查 cpuset/选核问题。
    print("cpuset: %s" % _range_str(cpuset()))
    print("loadavg: %s" % loadavg())
    print("picked cpu: %s" % pick_cpu())
