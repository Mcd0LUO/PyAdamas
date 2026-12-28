#!/usr/bin/env python3
"""tools/netbench/gate.py -- netio benchmark gate (repeatable A/B + stability).

Method (same .s, linked against baseline / candidate runtime; does not rebuild the compiler):
  1. build_rt.sh relinks runtime objects from the baseline compiler + changed TUs in
     this worktree into rt_base.o (baseline) and rt_new.o (candidate);
  2. baseline build/lead/pyadamas compiles tools/netbench/bench_netio.py to .s;
  3. the same .s links against each rt.o -- the only difference is runtime C, so
     generated code / bench logic are byte-identical;
  4. alternating A/B (flip base/new order each round to cancel drift), CPU pinning,
     min/median over rounds.

Usage:
  python3 tools/netbench/gate.py                      # all scenarios M=1,3,8, 3 rounds
  python3 tools/netbench/gate.py --runs 7 --ms 1,8     # stable method
  python3 tools/netbench/gate.py --only stream        # only scenarios whose name contains stream
  python3 tools/netbench/gate.py --stability 100 --ms 3,8
  python3 tools/netbench/gate.py --json /tmp/net.json --max-regress 5
  python3 tools/netbench/gate.py --runs 7 --ms 1,4,8   # includes M>=4 scaling second criterion
  python3 tools/netbench/gate.py --scale-baseline /tmp/scale.json  # compare with recorded scaling baseline
  python3 tools/netbench/gate.py --retry-rounds 0       # disable failure recheck rounds

Second criterion (M>=4 scaling ratio): the candidate runtime's T(M)/T(1) must not be
more than --scale-max-regress% (default 10%) below the baseline runtime's same-run
ratio; by default only multi-connection scenarios whose baseline scaling >=
--scale-min-base (default 1.25x) are checked (single-pair pp/udp and single-stream
stream inherently have M>1 below M=1 and are outside this criterion; their M>=4
absolute throughput is still covered by the same-M A/B criterion). With
--scale-baseline the baseline is replaced by recorded values.
Noise recheck rounds --retry-rounds (default 2): when the primary/second criterion
exceeds threshold, run --runs more rounds for the offending cell and rejudge,
filtering 10~20% false regressions from single-round spikes on shared hosts; real
regressions keep hitting. 0 = disabled.

Exit codes: 0 = no scenario regressed beyond threshold and (with --stability) all
passed; 1 = some regression/failure.
"""
import argparse, json, os, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BENCH = os.path.join(HERE, 'bench_netio.py')
LDFLAGS = ['-O2', '-pie', '-Wl,--eh-frame-hdr', '-Wl,--build-id', '-Wl,--gc-sections', '-lm', '-ldl']


def default_build():
    """Baseline compiler directory: prefer main repo build/lead (worktrees have no build artifacts)."""
    for p in (os.environ.get('PYADAMAS_LEAD_BUILD'),
              '/src/luo-proj/pyadamas/build/lead',
              os.path.join(ROOT, 'build', 'lead')):
        if p and os.path.exists(os.path.join(p, 'pyadamas')):
            return p
    return os.path.join(ROOT, 'build', 'lead')

# Scenarios: (name, env vars), matching docs/design/net.md.
SCEN = [
    ('pp-1p-8B',   {'NIO_KIND': 'pp', 'NIO_PAIRS': '1', 'NIO_ROUNDS': '3000', 'NIO_SIZE': '8'}),
    ('pp-8p-8B',   {'NIO_KIND': 'pp', 'NIO_PAIRS': '8', 'NIO_ROUNDS': '1500', 'NIO_SIZE': '8'}),
    ('pp-32p-8B',  {'NIO_KIND': 'pp', 'NIO_PAIRS': '32', 'NIO_ROUNDS': '500', 'NIO_SIZE': '8'}),
    ('stream-8B',  {'NIO_KIND': 'stream', 'NIO_ROUNDS': '40000', 'NIO_SIZE': '8'}),
    ('stream-64B', {'NIO_KIND': 'stream', 'NIO_ROUNDS': '40000', 'NIO_SIZE': '64'}),
    ('stream-4KB', {'NIO_KIND': 'stream', 'NIO_ROUNDS': '20000', 'NIO_SIZE': '4096'}),
    ('udp-1p-64B', {'NIO_KIND': 'udp', 'NIO_PAIRS': '1', 'NIO_ROUNDS': '3000', 'NIO_SIZE': '64'}),
    ('udp-8p-64B', {'NIO_KIND': 'udp', 'NIO_PAIRS': '8', 'NIO_ROUNDS': '1500', 'NIO_SIZE': '64'}),
    ('fanin-16w',  {'NIO_KIND': 'fanin', 'NIO_WORKERS': '16', 'NIO_ROUNDS': '200', 'NIO_SIZE': '8'}),
]
# Subset used by --stability for quick cross-M sharing and wake-path coverage.
STAB = ['pp-8p-8B', 'stream-4KB', 'udp-8p-64B', 'fanin-16w']


def sh(cmd, **kw):
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def loadavg():
    try:
        with open('/proc/loadavg') as f:
            return f.read().split()[0]
    except Exception:
        return '?'


def affinity():
    try:
        return sorted(os.sched_getaffinity(0))
    except Exception:
        return list(range(os.cpu_count() or 1))


def pin_args(args, m):
    if args.pin == 'none':
        return []
    if args.pin == 'auto':
        aff = affinity()
        cpus = aff[:max(1, min(m, len(aff)))]
    else:
        cpus = []
        for part in args.pin.split(','):
            if '-' in part:
                a, b = part.split('-')
                cpus.extend(range(int(a), int(b) + 1))
            else:
                cpus.append(int(part))
        if m <= len(cpus):
            cpus = cpus[:m]
    return ['taskset', '-c', ','.join(str(c) for c in cpus)]


def build(args, out):
    os.makedirs(out, exist_ok=True)
    bld = args.baseline_build
    bin_ = os.path.join(bld, 'pyadamas')
    if not os.path.exists(bin_):
        sys.exit('gate: 基线编译器不存在: ' + bin_)
    r = sh(['bash', os.path.join(HERE, 'build_rt.sh'), args.worktree, out],
           env={**os.environ, 'PYADAMAS_LEAD_BUILD': bld})
    if r.returncode != 0:
        sys.exit('gate: build_rt.sh 失败:\n' + r.stdout + r.stderr)
    s = sh([bin_, 'asm', BENCH])
    if s.returncode != 0:
        sys.exit('gate: asm 失败: ' + s.stderr[:400])
    with open(os.path.join(out, 'bench.s'), 'w') as f:
        f.write(s.stdout)
    exes = {}
    for v in ('base', 'new'):
        exe = os.path.join(out, 'bench_' + v)
        r = sh(['cc'] + LDFLAGS + [os.path.join(out, 'bench.s'),
                                   os.path.join(out, 'rt_%s.o' % v), '-o', exe])
        if r.returncode != 0:
            sys.exit('gate: 链接 %s 失败: %s' % (v, r.stderr[:400]))
        exes[v] = exe
    return exes


def parse(stdout):
    d = {}
    for line in stdout.splitlines():
        p = line.split()
        if len(p) == 2 and p[0] in ('ops', 'ns', 'bytes', 'wall_ns'):
            try:
                d[p[0]] = int(p[1])
            except ValueError:
                pass
    return d


def run_once(exe, env, m, args, attempts=3):
    e = dict(os.environ)
    e.update(env)
    e['PYADAMAS_VT_M'] = str(m)
    cmd = pin_args(args, m) + [exe]
    for _ in range(attempts):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, env=e,
                               timeout=args.timeout)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode != 0:
            continue
        d = parse(r.stdout)
        if 'ns' in d and d.get('ops', 0) > 0:
            return d
    return None


def metric(d, ns):
    if 'bytes' in d:
        return '%.1f MB/s' % (d['bytes'] / ns * 1000.0)
    return '%.1f kops/s' % (d['ops'] / ns * 1e6)


def load_scale_baseline(path):
    """Read a recorded M scaling baseline (scaling.py --json or this script's --json rows).

    Returns {(scenario, M>=4): scaling ratio T(M)/T(1)}. scaling.py rows carry
    scaling_vs_m1 directly; this script's rows are derived from min-method ns
    (prefers new_min, the candidate runtime).
    """
    with open(path) as f:
        d = json.load(f)
    by = {}
    for r in d.get('rows') or []:
        sc, m = r.get('scenario'), r.get('m')
        if sc is not None and m is not None:
            by.setdefault(sc, {})[int(m)] = r
    out = {}
    for name, ms in by.items():
        if 1 not in ms:
            continue
        r1 = ms[1]
        for m, r in ms.items():
            if m < 4:
                continue
            if isinstance(r.get('scaling_vs_m1'), (int, float)):
                out[(name, m)] = float(r['scaling_vs_m1'])
            elif isinstance(r1.get('new_min'), (int, float)) and \
                    isinstance(r.get('new_min'), (int, float)):
                out[(name, m)] = r1['new_min'] / r['new_min']
            elif isinstance(r1.get('base_min'), (int, float)) and \
                    isinstance(r.get('base_min'), (int, float)):
                out[(name, m)] = r1['base_min'] / r['base_min']
    return out


def scale_checks(rows, args, baseline):
    """M>=4 scaling second criterion: T(M)/T(1) (M=BASE runtime vs candidate runtime).

    rows is the A/B aggregate; min_x/med_x/pair_x are base/new ns ratios, equal to the
    same-M throughput ratio f(M) = T_new(M)/T_base(M). Using the same run as baseline,
    the relative scaling change is
        new_scale / base_scale = f(M) / f(1)
    -- baseline runtime and environment drift appear in both numerator and denominator
    and cancel naturally (reusing A/B robustness).
    """
    est = {'min': 'min_x', 'med': 'med_x', 'pair': 'pair_x'}[args.scale_est]
    by = {}
    for r in rows:
        by.setdefault(r['scenario'], {})[r['m']] = r
    out = []
    for name, _ in SCEN:
        ms = by.get(name)
        if not ms or 1 not in ms:
            continue
        for m in sorted(k for k in ms if k >= 4):
            r1, rm = ms[1], ms[m]
            base_scale = r1['base_min'] / rm['base_min']
            new_scale = r1['new_min'] / rm['new_min']
            f1, fm = r1[est], rm[est]
            ratio = fm / f1 if f1 else float('nan')
            min_ratio = (rm['min_x'] / r1['min_x']) if r1['min_x'] else float('nan')
            pair_ratio = rm['pair_x'] / r1['pair_x'] if r1['pair_x'] else float('nan')
            rec = baseline.get((name, m)) if baseline else None
            out.append({'scenario': name, 'm': m,
                        'base_scale': base_scale, 'new_scale': new_scale,
                        'ratio': ratio, 'min_ratio': min_ratio,
                        'pair_ratio': pair_ratio,
                        'recorded': rec,
                        'rec_ratio': (new_scale / rec) if rec else None})
    return out


def refresh_row(r):
    """Recompute aggregates from b_ns/n_ns/pairs (called after adding recheck samples)."""
    b, n = r['b_ns'], r['n_ns']
    r['base_min'] = min(b); r['new_min'] = min(n)
    r['base_med'] = statistics.median(b); r['new_med'] = statistics.median(n)
    r['min_x'] = r['base_min'] / r['new_min']
    r['med_x'] = r['base_med'] / r['new_med']
    r['pair_x'] = statistics.median([x / y for x, y in r['pairs']]) if r['pairs'] else 1.0
    ops = r.get('ops', 0); nb = r.get('bytes')
    if nb:
        r['tp'] = '%.1f MB/s' % (nb / r['new_med'] * 1000.0)
    else:
        r['tp'] = '%.1f kops/s' % (ops / r['new_med'] * 1e6)
    return r


def measure_cell(exes, env, m, a, rounds, failures, name):
    """Run rounds of alternating ABBA and return (base ns list, new ns list, pairs, last new observation)."""
    b_ns, n_ns, pairs = [], [], []
    d_new = {}
    for i in range(rounds):
        order = ('base', 'new') if i % 2 == 0 else ('new', 'base')
        got = {}
        for tag in order:
            d = run_once(exes[tag], env, m, a)
            if d is None:
                failures.append('%s M=%d %s' % (name, m, tag))
                continue
            got[tag] = d['ns']
            if tag == 'base':
                b_ns.append(d['ns'])
            else:
                n_ns.append(d['ns'])
                d_new = d
        if 'base' in got and 'new' in got:
            pairs.append((got['base'], got['new']))
    return b_ns, n_ns, pairs, d_new


def table(rows, args):
    hdr = ('%-12s %3s %11s %11s %11s %11s %8s %8s %8s  %s' %
           ('scenario', 'M', 'base_min', 'new_min', 'base_med', 'new_med',
            'pair_x', 'min_x', 'med_x', 'throughput(new)'))
    print(hdr)
    print('-' * len(hdr))
    for r in rows:
        print('%-12s %3d %11.2f %11.2f %11.2f %11.2f %8.2fx %8.2fx %8.2fx  %s' %
              (r['scenario'], r['m'], r['base_min'] / 1e6, r['new_min'] / 1e6,
               r['base_med'] / 1e6, r['new_med'] / 1e6,
               r['pair_x'], r['min_x'], r['med_x'], r['tp']))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--worktree', default=ROOT)
    ap.add_argument('--baseline-build', default=default_build())
    ap.add_argument('--out', default='/tmp/netbench-gate')
    ap.add_argument('--runs', type=int, default=3)
    ap.add_argument('--ms', default='1,3,8')
    ap.add_argument('--only', default=None)
    ap.add_argument('--pin', default='auto', help="auto / none / 30 / 40-47")
    ap.add_argument('--timeout', type=float, default=120.0)
    ap.add_argument('--max-regress', type=float, default=8.0,
                    help='逐轮配对中位比回退超过该百分比 → 门禁失败')
    ap.add_argument('--stability', type=int, default=0,
                    help='稳定性轮数（每场景每 M 连续跑 N 次）')
    ap.add_argument('--stability-max-fail-pct', type=float, default=1.0,
                    help='稳定性允许的失败百分比（默认 1%%：已知 udp-8p M=8 在共享机上有约 0.2%% 的既有退出期 flake，不算回退）')
    ap.add_argument('--stability-only', action='store_true',
                    help='只跑稳定性，不跑 A/B 性能表')
    ap.add_argument('--json', default=None)
    ap.add_argument('--scale-max-regress', type=float, default=10.0,
                    help='M>=4 缩放比 T(M)/T(1) 回退阈值（默认 10%%；<0 关闭第二判据）')
    ap.add_argument('--scale-est', choices=('pair', 'min', 'med'), default='pair',
                    help='缩放比估计量：pair（默认，逐轮配对中位比，和主判据同口径、抗漂移）/ min / med')
    ap.add_argument('--scale-min-base', type=float, default=1.25,
                    help='只在基线缩放 >= 该值时做第二判据（默认 1.25x：只查 M>=4 真有收益的多连接场景）')
    ap.add_argument('--scale-baseline', default=None,
                    help='可选：预先记录的缩放基线 JSON（scaling.py --json）；缺省用同一次运行的基线运行期')
    ap.add_argument('--retry-rounds', type=int, default=2,
                    help='主/第二判据超阈值时，对超阈值格追加 --runs 轮复核的次数（默认 2；0=关闭）')
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(a.worktree, 'runtime')):
        sys.exit('gate: --worktree 不是 pyadamas 仓库: ' + a.worktree)
    ms = [int(x) for x in a.ms.split(',')]
    baseline = None
    if a.scale_baseline:
        try:
            baseline = load_scale_baseline(a.scale_baseline)
        except (OSError, ValueError) as e:
            sys.exit('gate: 读缩放基线失败: %s' % e)
        if not baseline:
            sys.exit('gate: 缩放基线里没有可用的 M>=4 场景: ' + a.scale_baseline)
    exes = build(a, a.out)

    if a.stability:
        ok = fail = 0
        bad = []
        for name, env in SCEN:
            if name not in STAB:
                continue
            if a.only and a.only not in name:
                continue
            for m in ms:
                for i in range(a.stability):
                    d = run_once(exes['new'], env, m, a, attempts=1)
                    if d is None:
                        fail += 1
                        bad.append('%s M=%d run=%d' % (name, m, i))
                    else:
                        ok += 1
        pct = 100.0 * fail / max(1, ok + fail)
        print('stability: %d/%d 通过 (%.1f%%), 允许失败 %.1f%%' %
              (ok, ok + fail, 100.0 * ok / max(1, ok + fail), a.stability_max_fail_pct))
        for b in bad[:20]:
            print('  FAIL', b)
        if pct > a.stability_max_fail_pct:
            return 1
    if not a.stability_only:
        if a.scale_max_regress >= 0 and a.runs < 5:
            print('gate: 注意 --scale-max-regress 默认口径在 runs>=5 下校准；当前 runs=%d 时'
                  '第二判据噪声偏大，建议 --runs 7' % a.runs)
        rows = []
        failures = []
        t0 = time.time()
        l0 = float(loadavg())
        env_by = {name: env for name, env in SCEN}
        for name, env in SCEN:
            if a.only and a.only not in name:
                continue
            for m in ms:
                b_ns, n_ns, pairs, d_new = measure_cell(
                    exes, env, m, a, a.runs, failures, name)
                if len(b_ns) < (a.runs + 1) // 2 or len(n_ns) < (a.runs + 1) // 2:
                    failures.append('%s M=%d 有效样本不足 (base=%d new=%d)' %
                                    (name, m, len(b_ns), len(n_ns)))
                    continue
                rows.append(refresh_row({
                    'scenario': name, 'm': m, 'b_ns': b_ns, 'n_ns': n_ns,
                    'pairs': pairs,
                    'ops': d_new.get('ops', 0), 'bytes': d_new.get('bytes')}))
        rows_by = {(r['scenario'], r['m']): r for r in rows}
        sc = scale_checks(rows, a, baseline)
        # Noise recheck: rerun cells that exceed thresholds to filter single-run spikes on shared hosts.
        retries = a.retry_rounds
        while retries > 0:
            prim = [r for r in rows if (1.0 - r['pair_x']) * 100.0 > a.max_regress]
            sbad = []
            if a.scale_max_regress >= 0:
                if baseline is not None:
                    sbad = [(rows_by[(c['scenario'], c['m'])],
                             (1.0 - c['rec_ratio']) * 100.0) for c in sc
                            if c['recorded'] is not None and
                            c['recorded'] >= a.scale_min_base and
                            (1.0 - c['rec_ratio']) * 100.0 > a.scale_max_regress]
                else:
                    sbad = [(rows_by[(c['scenario'], c['m'])],
                             (1.0 - c['ratio']) * 100.0) for c in sc
                            if c['base_scale'] >= a.scale_min_base and
                            (1.0 - c['ratio']) * 100.0 > a.scale_max_regress]
            cand = sorted(prim, key=lambda r: r['pair_x'])[:1]
            cand += [r for r, _ in sorted(sbad, key=lambda t: -t[1])[:1]]
            targets = []
            for r in cand:
                if all(r is not t for t in targets):
                    targets.append(r)
            if not targets:
                break
            retries -= 1
            for r in targets:
                name, m = r['scenario'], r['m']
                add_b, add_n, add_p, _ = measure_cell(
                    exes, env_by[name], m, a, a.runs, failures, name)
                r['b_ns'] += add_b
                r['n_ns'] += add_n
                r['pairs'] += add_p
                r['retried'] = r.get('retried', 0) + 1
                refresh_row(r)
                print('复核：%s M=%d 追加 %d 轮（共 %d 轮）→ pair_x %.3f / min_x %.3f' %
                      (name, m, a.runs, len(r['b_ns']), r['pair_x'], r['min_x']))
            sc = scale_checks(rows, a, baseline)
        table(rows, a)
        if not rows:
            print('GATE FAIL: 无有效样本')
            return 1
        if a.scale_max_regress >= 0:
            if not sc:
                print('M 缩放第二判据: SKIP（需 --ms 同时含 1 和 >=4，当前 %s）' % a.ms)
            elif baseline is not None:
                print()
                print('M 缩放第二判据（M>=4 的 T(M)/T(1)；参考 = 记录基线 %s；阈值 -%.0f%%）：' %
                      (a.scale_baseline, a.scale_max_regress))
                print('  %-12s %3s %9s %9s %9s' %
                      ('scenario', 'M', 'new_scale', 'recorded', 'new/rec'))
                for c in sc:
                    if c['recorded'] is None:
                        continue
                    bad = (c['recorded'] >= a.scale_min_base and
                           (1.0 - c['rec_ratio']) * 100.0 > a.scale_max_regress)
                    print('  %-12s %3d %8.2fx %8.2fx %8.3fx  %s' %
                          (c['scenario'], c['m'], c['new_scale'], c['recorded'],
                           c['rec_ratio'], 'FAIL' if bad else 'ok'))
            else:
                print()
                print('M 缩放第二判据（M>=4 的 T(M)/T(1)；参考 = 同一次运行的基线运行期；'
                      '阈值 -%.0f%%；只查基线缩放 >= %.2fx 的场景）：' %
                      (a.scale_max_regress, a.scale_min_base))
                print('  %-12s %3s %9s %9s %9s %9s' %
                      ('scenario', 'M', 'base_scale', 'new_scale', a.scale_est, 'min'))
                for c in sc:
                    ok_base = c['base_scale'] >= a.scale_min_base
                    bad = ok_base and (1.0 - c['ratio']) * 100.0 > a.scale_max_regress
                    print('  %-12s %3d %8.2fx %8.2fx %8.3fx %8.3fx  %s' %
                          (c['scenario'], c['m'], c['base_scale'], c['new_scale'],
                           c['ratio'], c['min_ratio'],
                           'FAIL' if bad else ('skip' if not ok_base else 'ok')))
        # Gate on paired per-round median ratio (pair_x) to cancel host load drift across alternating A/B runs.
        worst = min(rows, key=lambda r: r['pair_x'] - 1.0)
        print('elapsed %.1fs；loadavg %.2f -> %.2f；最差配对中位比 %s M=%d %.2fx（min %.2fx / 中位 %.2fx）' %
              (time.time() - t0, l0, float(loadavg()), worst['scenario'], worst['m'],
               worst['pair_x'], worst['min_x'], worst['med_x']))
        if a.json:
            with open(a.json, 'w') as f:
                json.dump({'worktree': a.worktree, 'runs': a.runs,
                           'max_regress': a.max_regress,
                           'scale_max_regress': a.scale_max_regress,
                           'scale_est': a.scale_est,
                           'scale_min_base': a.scale_min_base,
                           'scale_baseline': a.scale_baseline,
                           'retry_rounds': a.retry_rounds,
                           'rows': rows, 'scale_checks': sc}, f, indent=1)
        fails = []
        if (1.0 - worst['pair_x']) * 100.0 > a.max_regress:
            fails.append('GATE FAIL: %s M=%d 配对中位回退 %.1f%% > %.1f%%' %
                         (worst['scenario'], worst['m'], (1.0 - worst['pair_x']) * 100.0,
                          a.max_regress))
        if a.scale_max_regress >= 0:
            if baseline is not None:
                sbad = [c for c in sc if c['recorded'] is not None and
                        c['recorded'] >= a.scale_min_base and
                        (1.0 - c['rec_ratio']) * 100.0 > a.scale_max_regress]
                if sbad:
                    w = min(sbad, key=lambda c: c['rec_ratio'])
                    fails.append('GATE FAIL: %s M=%d 缩放比 %.2fx 低于记录基线 %.2fx 的 %.1f%%（阈值 %.0f%%）' %
                                 (w['scenario'], w['m'], w['new_scale'], w['recorded'],
                                  (1.0 - w['rec_ratio']) * 100.0, a.scale_max_regress))
            else:
                sbad = [c for c in sc if c['base_scale'] >= a.scale_min_base and
                        (1.0 - c['ratio']) * 100.0 > a.scale_max_regress]
                if sbad:
                    w = min(sbad, key=lambda c: c['ratio'])
                    fails.append('GATE FAIL: %s M=%d 缩放比 %.2fx 低于基线运行期 %.2fx 的 %.1f%%（阈值 %.0f%%）' %
                                 (w['scenario'], w['m'], w['new_scale'], w['base_scale'],
                                  (1.0 - w['ratio']) * 100.0, a.scale_max_regress))
        if failures:
            fails.append('GATE FAIL: %d 次运行失败/样本不足' % len(failures))
        if fails:
            for msg in fails:
                print(msg)
            for f in failures[:12]:
                print('  FAIL', f)
            return 1
        n_retry = sum(r.get('retried', 0) for r in rows)
        if n_retry:
            print('噪声复核：%d 格次追加了样本（累计被测格数 %d）' % (n_retry, len(rows)))
        if a.scale_max_regress >= 0:
            print('GATE PASS: 所有场景配对中位回退 <= %.1f%%；M>=4 缩放比回退 <= %.0f%%'
                  % (a.max_regress, a.scale_max_regress))
        else:
            print('GATE PASS: 所有场景配对中位回退 <= %.1f%%（M>=4 缩放第二判据已关闭）'
                  % a.max_regress)
    return 0


if __name__ == '__main__':
    sys.exit(main())
