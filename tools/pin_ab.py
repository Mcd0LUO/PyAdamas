#!/usr/bin/env python3
"""pin_ab.py —— 两个（或多个）已编译二进制的配对墙钟 A/B（pin-min 口径）。

用途：比较「同一程序、不同编译器/不同开关/不同布局」产出的可执行文件，
或和 Go/C++ 对照二进制比。与 tools/abbench.sh 的区别：abbench 比的是**编译器**
（两个 worktree 各自编译源码），本脚本比的是**已有的二进制**——适合做代码布局/
对齐类实验（同一份 asm 手改 padding 后 as+ld 重链），避免每轮重编编译器。

口径（沿用 bench/pinbench.py 的 pin-min 约定）：
  * 从 cpuset 里按 /proc/stat 忙闲挑一个空闲逻辑核，taskset 绑核；
  * 每轮每个二进制各跑一次，顺序按轮轮转 + 奇数轮反转（ABBA），
    系统漂移平均到各候选而不是系统性压在某一个上；
  * 报 min（干净样本）与 median；另报逐轮配对比值中位（最稳的判据）。

用法：
  python3 tools/pin_ab.py 31 auto BASE=/tmp/a NEW=/tmp/b GO=/tmp/c
  python3 tools/pin_ab.py 61 95 BASE=/tmp/a NEW=/tmp/b
  第一个参数 = 轮数；第二个 = CPU 编号或 auto；其余 = 标签=路径。
  输出：每个候选的 min/median 毫秒，以及相对第一个候选（BASE）的比值。
  比值的读法：<1 = 更快；判据优先看 PAIRED（逐轮配对中位），
  其 p25/p75 覆盖 1.0 时视为噪声。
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
