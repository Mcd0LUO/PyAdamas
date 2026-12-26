#!/usr/bin/env python3
"""Paired wall-clock A/B of two or more prebuilt binaries (pin-min protocol).

Compares executables produced by the same program with different compilers, flags, or
layouts, or against reference binaries built in Go or Cpp. Unlike tools/abbench.sh,
which compares compilers that each build sources in their own worktree, this script
compares existing binaries, so it suits code-layout/alignment experiments (e.g. patch
padding in one asm and relink with as+ld) without rebuilding the compiler each round.
Protocol (bench/pinbench.py pin-min convention): pick a free logical CPU from the cpuset
by /proc/stat load and pin it with taskset; each round runs every binary once in rotating
order, reversed on odd rounds (ABBA), so drift spreads across candidates. Reports min
(clean samples) and median, plus the median paired per-round ratio (PAIRED, the primary
criterion; p25/p75 covering 1.0 means noise; <1 is faster).
Usage: python3 tools/pin_ab.py ROUNDS CPU|auto LABEL=PATH ...; output lists min/median ms
per candidate and ratios relative to the first candidate (BASE).
"""

import statistics
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'bench'))
import pinbench  # noqa: E402


def run_once(cpu, path):
    t0 = time.perf_counter()
    p = subprocess.run(['taskset', '-c', str(cpu), path],
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    t1 = time.perf_counter()
    if p.returncode != 0:
        raise SystemExit('pin_ab: 运行失败 %s: %s'
                         % (path, p.stderr.decode('utf-8', 'replace')[:300]))
    return t1 - t0


def main():
    if len(sys.argv) < 4:
        raise SystemExit(__doc__.strip().splitlines()[0] +
                         '\n用法见脚本头注释：pin_ab.py <轮数> <cpu|auto> LABEL=path ...')
    rounds = int(sys.argv[1])
    cpu_arg = sys.argv[2]
    specs = sys.argv[3:]
    labels, paths = [], []
    for spec in specs:
        if '=' not in spec:
            raise SystemExit('pin_ab: 参数需为 标签=路径：%r' % spec)
        label, path = spec.split('=', 1)
        if not Path(path).is_file():
            raise SystemExit('pin_ab: 找不到 %s' % path)
        labels.append(label)
        paths.append(path)
    if len(labels) < 2:
        raise SystemExit('pin_ab: 至少给两个候选')
    cpu = pinbench.pick_cpu(cpu_arg)
    try:
        pinbench.warm_cpu(cpu, 200)
    except Exception:  # freq boost failure does not affect correctness
        pass
    samples = {lb: [] for lb in labels}
    for p in paths:  # warmup once per side to exclude cold cache and page faults
        run_once(cpu, p)
    order = list(range(len(paths)))
    for r in range(rounds):
        seq = list(reversed(order)) if r % 2 else list(order)
        rot = r % len(seq)
        seq = seq[rot:] + seq[:rot]
        for i in seq:
            samples[labels[i]].append(run_once(cpu, paths[i]))
    print('cpu=%s rounds=%d loadavg=%s'
          % (cpu, rounds, pinbench.fmt_loadavg(pinbench.loadavg())))
    nd = {}
    for lb in labels:
        s = sorted(samples[lb])
        nd[lb] = {'min': s[0], 'med': statistics.median(s)}
        print('%-8s min=%7.2fms med=%7.2fms med/min=%.3f'
              % (lb, s[0] * 1e3, nd[lb]['med'] * 1e3, nd[lb]['med'] / s[0]))
    base = labels[0]
    for lb in labels[1:]:
        paired = sorted(samples[lb][i] / samples[base][i] for i in range(rounds))
        print('RATIO %-8s/%-8s min=%.4f med=%.4f | PAIRED med=%.4f p25=%.4f p75=%.4f'
              % (lb, base, nd[lb]['min'] / nd[base]['min'],
                 nd[lb]['med'] / nd[base]['med'], statistics.median(paired),
                 paired[len(paired) // 4], paired[3 * len(paired) // 4]))


if __name__ == '__main__':
    main()
