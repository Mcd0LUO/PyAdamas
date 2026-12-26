#!/usr/bin/env python3
"""innerloop_pad.py -- two-pass address-feedback search for dead-zone padding delta on depth>=2 hot natural loops (opt-in).

Background: for queue_sim's simulate inner while (depth=2), shifting the whole loop over
0..63B produced measured wall clocks of 0.988-1.316 (point-wise r=0.999 across two
independent windows) while Ir/Bc/Bcm stayed identical -- a pure front-end address effect,
and most naturally aligned points fall in the slow band. The compiler exposes only a fixed
delta interface (PYADAMAS_INNERLOOP_PAD=<n>, off by default, fail-closed: emits nothing
when there is no depth>=2 loop or no dead point where the previous emitted block ends with
an unconditional jump/return). This tool does address feedback: compile a delta=0 baseline
first, then compile each delta and measure paired, choosing delta by the median of
per-round paired ratios.

Usage:
  # search + recheck (private cache/work dirs; does not touch build/lead modcache)
  python3 tools/innerloop_pad.py search --bench bench/realistic/queue_sim.py \
      --compiler build/lead/pyadamas --cache /tmp/ilp/cache --work /tmp/ilp \
      --deltas 1-63 --rounds 7 --final-rounds 31 -o /tmp/ilp/qs.pad

Method (same as tools/pin_ab.py / bench/pinbench.py):
  * CPU pinning (auto picks an idle core from /proc/stat), each candidate runs once per
    round with rotating order + odd-round reversal (ABBA);
  * criterion = median of per-round paired ratios; recheck requires p75 < 1.0 to claim a
    gain, otherwise reports neutral;
  * every delta candidate's stdout must match the baseline byte-for-byte, else that delta
    is dropped (not trusted).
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
    """Rotate + ABBA; return {label: [per-round paired ratios]} and raw samples."""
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

    # 1) delta=0 baseline + stdout sample
    base = str(work / 'base')
    build(a.compiler, str(cache), a.bench, base, 0)
    rc, out0, err = run_pinned(cpu, base)
    if rc != 0:
        raise SystemExit('innerloop_pad: 基线运行失败: %s' % err[:300])
    m0 = md5(base)
    print('  δ=0 基线 md5=%s stdout=%r' % (m0[:12], out0[:40]))

    # 2) compile each delta + stdout equivalence check (fail-closed: when the mechanism is a no-op all md5 match)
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

    # 3) first pass: coarse measurement (rotation, per-round paired median)
    tbase, times, paired = measure(cpu, base, cands, a.rounds)
    summ = summarize(paired, a.rounds)
    ranked = sorted(summ.items(), key=lambda kv: kv[1]['med'])
    print('  第一遍 %d 轮：best=%s med=%.4f p25=%.4f p75=%.4f'
          % (a.rounds, ranked[0][0], ranked[0][1]['med'],
             ranked[0][1]['p25'], ranked[0][1]['p75']))
    top = [lb for lb, _ in ranked[:a.finalists]]
    print('  复核候选: %s' % ','.join(top))

    # 4) second pass: top candidates vs baseline paired recheck (independent sampling)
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
