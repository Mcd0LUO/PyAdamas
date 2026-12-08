#!/usr/bin/env python3
"""as_profile.py —— 大文件编译各阶段计时（多次取中位数，口径固定）。

注意：`asm` 子命令把 3MB+ 汇编写到 stdout，逐行刷写使其耗时远超 codegen
（第 154 轮实测：asm 1388ms vs build 全流程 240ms）——codegen 时间请用
「build 总时长 − as 时长 − check 时长」估算，不要用 asm 子命令。

用法：python3 tools/as_profile.py [重复份数，默认 300] [每项重复次数，默认 3]
输出：check / asm 生成 / as 汇编 / build 全流程 的中位数毫秒数与产物大小。
口径：源文件 = tests/run/01_basics.py 重复 N 份（默认 300 ≈ 6900 行）。
汇编调用与 driver 一致：as -o <obj> <asm>（GNU as，ELF）。
"""
import subprocess, sys, time, os, statistics

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.environ.get('PYADAMAS_BIN', os.path.join(ROOT, 'build/lead/pyadamas'))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
REP = int(sys.argv[2]) if len(sys.argv) > 2 else 3

base = open(os.path.join(ROOT, 'tests/run/01_basics.py'), encoding='utf-8').read()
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
