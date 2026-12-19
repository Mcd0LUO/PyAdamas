#!/usr/bin/env python3
"""innerloop_pad.py —— depth>=2 热自然循环「死区 padding」δ 的两遍地址反馈搜索（opt-in）。

背景（R42/qsim18）：queue_sim 的 simulate 内层 while（depth=2）整体平移 0..63B
的族实测墙钟 0.988–1.316（两个独立窗口逐点 r=0.999），而 Ir/Bc/Bcm 完全不变
—— 纯前端地址效应，且自然对齐点多数落在慢带。编译器侧只暴露固定 δ 接口
（PYADAMAS_INNERLOOP_PAD=<n>，默认关、fail-closed：无深度>=2 循环或找不到
「上一发射块以无条件跳转/返回结束」的死点就什么都不发），本工具做**地址反馈**：
先编译 δ=0 基线，再逐个 δ 编译并配对测量，按逐轮配对比值中位选 δ。

用法：
  # 搜索 + 复核（私有 cache/work 目录，不碰 build/lead 的 modcache）
  python3 tools/innerloop_pad.py search --bench bench/realistic/queue_sim.py \
      --compiler build/lead/pyadamas --cache /tmp/ilp/cache --work /tmp/ilp \
      --deltas 1-63 --rounds 7 --final-rounds 31 -o /tmp/ilp/qs.pad

口径（同 tools/pin_ab.py / bench/pinbench.py）：
  * 绑核（auto 按 /proc/stat 挑空闲核），每轮每个候选各跑一次、顺序轮转 +
    奇数轮反转（ABBA）；
  * 判据 = 逐轮配对比值中位；复核要求 p75 < 1.0 才宣称收益，否则报中性；
  * 所有 δ 候选的 stdout 必须与基线逐字节相同，否则剔除该 δ（不采信）。
"""
import argparse
import hashlib
import json
import os
import statistics
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'bench'))
import pinbench  # noqa: E402

ENV = 'PYADAMAS_INNERLOOP_PAD'


def build(compiler, cache, bench, out, delta):
    env = dict(os.environ)
    env['PYADAMAS_CACHE_DIR'] = cache
    env.pop(ENV, None)
    if delta:
        env[ENV] = str(delta)
    r = subprocess.run([compiler, 'build', '-O2', bench, '-o', out],
                       env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit('innerloop_pad: 编译失败 δ=%s: %s' % (delta, r.stderr[-800:]))
    return out


def run_pinned(cpu, path):
    r = subprocess.run(['taskset', '-c', str(cpu), path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return r.returncode, r.stdout, r.stderr


def md5(path):
    h = hashlib.md5()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def timed_run(cpu, path):
    import time
    t0 = time.perf_counter()
    rc, out, err = run_pinned(cpu, path)
    dt = time.perf_counter() - t0
    if rc != 0:
        raise SystemExit('innerloop_pad: 运行失败 %s: %s' % (path, err[:300]))
    return dt, out


def measure(cpu, base, cands, rounds):
    """轮转 + ABBA，返回 {label: [逐轮配对 ratio]} 与原始样本。"""
    for p in [base] + list(cands.values()):
        rc, _, err = run_pinned(cpu, p)  # warmup
        if rc != 0:
            raise SystemExit('innerloop_pad: warmup 失败 %s: %s' % (p, err[:300]))
    labels = list(cands.keys())
    times = {lb: [] for lb in labels}
    tbase = []
    for r in range(rounds):
        seq = list(range(len(labels)))
        if r % 2:
            seq = list(reversed(seq))
        rot = r % len(seq)
        seq = seq[rot:] + seq[:rot]
        tb, _ = timed_run(cpu, base)
        tbase.append(tb)
        for i in seq:
            lb = labels[i]
            dt, _ = timed_run(cpu, cands[lb])
            times[lb].append(dt)
    paired = {}
    for lb in labels:
        xs = sorted(times[lb][i] / tbase[i] for i in range(rounds))
        paired[lb] = xs
    return tbase, times, paired


def summarize(paired, rounds):
    out = {}
    for lb, xs in paired.items():
        out[lb] = {
            'med': statistics.median(xs),
            'p25': xs[len(xs) // 4],
            'p75': xs[3 * len(xs) // 4],
            'min': xs[0],
        }
    return out


def parse_deltas(spec):
    ds = []
    for part in spec.split(','):
        if '-' in part:
            lo, hi = part.split('-', 1)
            ds += list(range(int(lo), int(hi) + 1))
        elif part:
            ds.append(int(part))
    return [d for d in ds if d > 0]


def cmd_search(a):
    work = Path(a.work)
    work.mkdir(parents=True, exist_ok=True)
    cache = Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    if not Path(a.compiler).is_file():
        raise SystemExit('innerloop_pad: 找不到编译器 %s' % a.compiler)
    if not Path(a.bench).is_file():
        raise SystemExit('innerloop_pad: 找不到用例 %s' % a.bench)
    cpu = pinbench.pick_cpu(a.cpu)
    print('innerloop_pad: cpu=%s loadavg=%s bench=%s'
          % (cpu, pinbench.fmt_loadavg(pinbench.loadavg()), a.bench))

    # 1) δ=0 基线 + stdout 采样
    base = str(work / 'base')
    build(a.compiler, str(cache), a.bench, base, 0)
    rc, out0, err = run_pinned(cpu, base)
    if rc != 0:
        raise SystemExit('innerloop_pad: 基线运行失败: %s' % err[:300])
    m0 = md5(base)
    print('  δ=0 基线 md5=%s stdout=%r' % (m0[:12], out0[:40]))

    # 2) 逐 δ 编译 + stdout 等价校验（fail-closed：机制 no-op 时全部 md5 相同）
    cands = {}
    skipped = []
    for d in parse_deltas(a.deltas):
        out = str(work / ('d%d' % d))
        build(a.compiler, str(cache), a.bench, out, d)
        if md5(out) == m0:
            skipped.append((d, 'no-op'))
            continue
        rc, outb, err = run_pinned(cpu, out)
        if rc != 0 or outb != out0:
            skipped.append((d, 'stdout 不等价'))
            continue
        cands['d%d' % d] = out
    print('  可测 δ: %d 个；跳过 %d 个（%s）'
          % (len(cands), len(skipped),
             ','.join('%d:%s' % s for s in skipped[:6]) + ('…' if len(skipped) > 6 else '')))
    if not cands:
        print('innerloop_pad: 机制对本用例 no-op（无 depth>=2 循环或没有死点锚点）——无推荐 δ')
        return 0

    # 3) 第一遍：粗测（轮转、逐轮配对中位）
    tbase, times, paired = measure(cpu, base, cands, a.rounds)
    summ = summarize(paired, a.rounds)
    ranked = sorted(summ.items(), key=lambda kv: kv[1]['med'])
    print('  第一遍 %d 轮：best=%s med=%.4f p25=%.4f p75=%.4f'
          % (a.rounds, ranked[0][0], ranked[0][1]['med'],
             ranked[0][1]['p25'], ranked[0][1]['p75']))
    top = [lb for lb, _ in ranked[:a.finalists]]
    print('  复核候选: %s' % ','.join(top))

    # 4) 第二遍：top 候选 vs 基线配对复核（独立采样）
    final_cands = {lb: cands[lb] for lb in top}
    _, _, paired2 = measure(cpu, base, final_cands, a.final_rounds)
    summ2 = summarize(paired2, a.final_rounds)
    ranked2 = sorted(summ2.items(), key=lambda kv: kv[1]['med'])
    best, st = ranked2[0]
    verdict = 'claim' if st['p75'] < 1.0 and st['med'] < 0.995 else 'neutral'
    for lb, s in ranked2:
        print('  RATIO %-4s /base med=%.4f p25=%.4f p75=%.4f min=%.4f'
              % (lb, s['med'], s['p25'], s['p75'], s['min']))
    print('innerloop_pad: 判定=%s 推荐 δ=%s（复核 med=%.4f p25=%.4f p75=%.4f，%d 轮）'
          % (verdict, best[1:], st['med'], st['p25'], st['p75'], a.final_rounds))
    print('复现：PYADAMAS_INNERLOOP_PAD=%s %s build -O2 %s -o <out>'
          % (best[1:], a.compiler, a.bench))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        import shutil
        shutil.copy2(cands[best], a.out)
        print('  已复制推荐产物到 %s' % a.out)
    if a.json:
        print(json.dumps({
            'bench': a.bench, 'cpu': cpu, 'rounds': a.rounds,
            'final_rounds': a.final_rounds, 'verdict': verdict,
            'recommended_delta': int(best[1:]),
            'measured': {k: st for k, (_, st) in
                         ((lb, (None, s)) for lb, s in summ2.items())},
            'skipped': skipped,
            'first_pass': {lb: s for lb, s in summ.items()},
        }, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('search', help='搜索 δ 并复核（推荐入口）')
    s.add_argument('--bench', required=True)
    s.add_argument('--compiler', required=True)
    s.add_argument('--cache', required=True, help='私有 modcache 目录（不碰 build/lead/modcache）')
    s.add_argument('--work', required=True, help='临时产物目录')
    s.add_argument('--deltas', default='1-63', help='候选 δ（默认 1-63）')
    s.add_argument('--cpu', default='auto')
    s.add_argument('--rounds', type=int, default=7)
    s.add_argument('--finalists', type=int, default=3)
    s.add_argument('--final-rounds', type=int, default=31,
                   dest='final_rounds')
    s.add_argument('-o', '--out', default='')
    s.add_argument('--json', action='store_true')
    s.set_defaults(func=cmd_search)
    a = ap.parse_args()
    return a.func(a)


if __name__ == '__main__':
    sys.exit(main())
