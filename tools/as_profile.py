#!/usr/bin/env python3
"""Time each compilation stage on a large source (median of repeated runs).

Caveat: the `asm` subcommand streams 3MB+ of assembly to stdout line by line, far slower
than codegen; estimate codegen as build total - as - check and do not use it for timing.
Usage: python3 tools/as_profile.py [copies, default 300] [repeats, default 3]
Output: median milliseconds and artifact sizes for check / asm generation / as / build.
Input: tests/run/scalar_ops_strings.py repeated N times (default 300, about 6900 lines);
assembly runs `as -o <obj> <asm>` (GNU as, ELF), matching the driver.
"""
import subprocess, sys, time, os, statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get('PYADAMAS_BIN', os.path.join(ROOT, 'build/lead/pyadamas'))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
REP = int(sys.argv[2]) if len(sys.argv) > 2 else 3

base = open(os.path.join(ROOT, 'tests/run/scalar_ops_strings.py'), encoding='utf-8').read()
src = base * N
SRC = '/tmp/as_profile_src.py'
ASM = '/tmp/as_profile_src.s'
OBJ = '/tmp/as_profile_src.o'
open(SRC, 'w', encoding='utf-8').write(src)
print('lines:', src.count(chr(10)), 'reps:', REP)

def timed(cmd, out=None):
    ts = []
    rc = 0
    for _ in range(REP):
        t = time.perf_counter()
        with open(out if out else os.devnull, 'wb') as f:
            r = subprocess.run(cmd, stdout=f, stderr=subprocess.PIPE)
        ts.append((time.perf_counter() - t) * 1000.0)
        rc = r.returncode
    return statistics.median(ts), rc

rows = []
ms, rc = timed([BIN, 'check', SRC]); rows.append(('check', ms, rc))
ms, rc = timed([BIN, 'asm', SRC], out=ASM); rows.append(('codegen(asm)', ms, rc))
if os.path.exists(ASM):
    ms, rc = timed(['as', '-o', OBJ, ASM]); rows.append(('as', ms, rc))
    print('asm size:', os.path.getsize(ASM) // 1024, 'KB')
else:
    rows.append(('as', 0.0, 1))
ms, rc = timed([BIN, 'build', '-O2', '-o', '/tmp/as_profile_bin', SRC]); rows.append(('build -O2', ms, rc))
print('| 阶段 | 中位数(ms) | rc |')
print('|---|---|---|')
for name, ms, rc in rows:
    print('| %s | %.0f | %d |' % (name, ms, rc))
