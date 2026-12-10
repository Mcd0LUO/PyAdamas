#!/usr/bin/env python3
"""tools/netbench/gate.py —— netio 基准门禁（可重复 A/B + 稳定性）。

口径（同一份 .s，链接基线 / 候选运行期；不重建编译器）：
  1. build_rt.sh 用基线编译器的运行期对象 + 本 worktree 改动 TU 重组成
     rt_base.o（基线）与 rt_new.o（候选）；
  2. 基线 build/lead/pyadamas 把 tools/netbench/bench_netio.py 编成 .s；
  3. 同一 .s 分别与两个 rt.o 链接 —— 两边唯一差别就是运行期 C，
     生成代码/基准逻辑逐字节相同；
  4. 交替 A/B（每轮 base/new 顺序翻转抵消漂移），绑核，多轮取 min/中位。

用法：
  python3 tools/netbench/gate.py                      # 全场景 M=1,3,8，3 轮
  python3 tools/netbench/gate.py --runs 7 --ms 1,8     # 稳定口径
  python3 tools/netbench/gate.py --only stream        # 只跑名字含 stream 的场景
  python3 tools/netbench/gate.py --stability 100 --ms 3,8
  python3 tools/netbench/gate.py --json /tmp/net.json --max-regress 5

退出码：0 = 全部场景无超过阈值的回退且（--stability 时）全通过；1 = 有回退/失败。
"""
import argparse, json, os, statistics, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
BENCH = os.path.join(HERE, 'bench_netio.py')
LDFLAGS = ['-O2', '-pie', '-Wl,--eh-frame-hdr', '-Wl,--build-id', '-Wl,--gc-sections', '-lm', '-ldl']


def default_build():
    """基线编译器目录：优先主仓库 build/lead（worktree 里没有构建产物）。"""
    for p in (os.environ.get('PYADAMAS_LEAD_BUILD'),
              '/src/luo-proj/pyadamas/build/lead',
              os.path.join(ROOT, 'build', 'lead')):
        if p and os.path.exists(os.path.join(p, 'pyadamas')):
            return p
    return os.path.join(ROOT, 'build', 'lead')

# 场景：(名字, 环境变量)。与 docs/net-lib-design.md 的 net 性能表一致。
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
# --stability 默认只压这几个（跨 M 共享/唤醒路径都覆盖到，单轮 <1s）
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
    r = sh(['bash', os.path.join(HERE, 'build_rt.sh'), args.worktree, out])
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
    a = ap.parse_args()
    if not os.path.isdir(os.path.join(a.worktree, 'runtime')):
        sys.exit('gate: --worktree 不是 pyadamas 仓库: ' + a.worktree)
    ms = [int(x) for x in a.ms.split(',')]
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
        rows = []
        failures = []
        t0 = time.time()
        l0 = float(loadavg())
        for name, env in SCEN:
            if a.only and a.only not in name:
                continue
            for m in ms:
                bres, nres = [], []
                pairs = []
                for i in range(a.runs):
                    seq = (('base', bres), ('new', nres)) if i % 2 == 0 else (('new', nres), ('base', bres))
                    b0 = n0 = None
                    for tag, acc in seq:
                        d = run_once(exes[tag], env, m, a)
                        if d is None:
                            acc.append(None)
                            failures.append('%s M=%d %s' % (name, m, tag))
                            continue
                        acc.append(d)
                        if tag == 'base':
                            b0 = d['ns']
                        else:
                            n0 = d['ns']
                    if b0 and n0:
                        pairs.append((b0, n0))
                bres = [x for x in bres if x]
                nres = [x for x in nres if x]
                if len(bres) < (a.runs + 1) // 2 or len(nres) < (a.runs + 1) // 2:
                    failures.append('%s M=%d 有效样本不足 (base=%d new=%d)' %
                                    (name, m, len(bres), len(nres)))
                    continue
                bmin = min(r['ns'] for r in bres); nmin = min(r['ns'] for r in nres)
                bmed = statistics.median([r['ns'] for r in bres])
                nmed = statistics.median([r['ns'] for r in nres])
                pair_x = statistics.median([b / n for b, n in pairs]) if pairs else 1.0
                rows.append({'scenario': name, 'm': m,
                             'base_min': bmin, 'new_min': nmin,
                             'base_med': bmed, 'new_med': nmed,
                             'min_x': bmin / nmin, 'med_x': bmed / nmed,
                             'pair_x': pair_x,
                             'tp': metric(nres[0], nmed)})
        table(rows, a)
        if not rows:
            print('GATE FAIL: 无有效样本')
            return 1
        # 门禁判据用「逐轮配对中位比」（pair_x）：交替 A/B 下相邻两跑共享同一段
        # 机器负载，配对比值能抵消漂移；min/中位比只作参考（共享机器上会被
        # 别人的负载随机抬升）。
        worst = min(rows, key=lambda r: r['pair_x'] - 1.0)
        print('elapsed %.1fs；loadavg %.2f -> %.2f；最差配对中位比 %s M=%d %.2fx（min %.2fx / 中位 %.2fx）' %
              (time.time() - t0, l0, float(loadavg()), worst['scenario'], worst['m'],
               worst['pair_x'], worst['min_x'], worst['med_x']))
        if a.json:
            with open(a.json, 'w') as f:
                json.dump({'worktree': a.worktree, 'runs': a.runs,
                           'max_regress': a.max_regress, 'rows': rows}, f, indent=1)
        if (1.0 - worst['pair_x']) * 100.0 > a.max_regress:
            print('GATE FAIL: %s M=%d 配对中位回退 %.1f%% > %.1f%%' %
                  (worst['scenario'], worst['m'], (1.0 - worst['pair_x']) * 100.0,
                   a.max_regress))
            return 1
        if failures:
            print('GATE FAIL: %d 次运行失败/样本不足' % len(failures))
            for f in failures[:12]:
                print('  FAIL', f)
            return 1
        print('GATE PASS: 所有场景配对中位回退 <= %.1f%%' % a.max_regress)
    return 0


if __name__ == '__main__':
    sys.exit(main())
