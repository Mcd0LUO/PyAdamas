#!/usr/bin/env python3
# tools/netbench/ab.py —— netio A/B：同一 .s 分别链接基线/改动运行期，交替测量取中位数。
# 用法: ab.py <outdir> [--runs N] [--only kind]
import argparse, os, subprocess, statistics, sys

ROOT = '/src/luo-proj/pyadamas'
BIN = ROOT + '/build/lead/pyadamas'
WT = '/src/luo-proj/.wt/p17-netio'
BENCH = WT + '/tools/netbench/bench_netio.py'
LDFLAGS = ['-O2', '-pie', '-Wl,--eh-frame-hdr', '-Wl,--build-id', '-Wl,--gc-sections', '-lm', '-ldl']

SCEN = [
    # name, env
    ('pp-1p-8B',      {'NIO_KIND':'pp','NIO_PAIRS':'1','NIO_ROUNDS':'3000','NIO_SIZE':'8'}),
    ('pp-8p-8B',      {'NIO_KIND':'pp','NIO_PAIRS':'8','NIO_ROUNDS':'1500','NIO_SIZE':'8'}),
    ('pp-32p-8B',     {'NIO_KIND':'pp','NIO_PAIRS':'32','NIO_ROUNDS':'500','NIO_SIZE':'8'}),
    ('stream-64B',    {'NIO_KIND':'stream','NIO_ROUNDS':'40000','NIO_SIZE':'64'}),
    ('stream-4KB',    {'NIO_KIND':'stream','NIO_ROUNDS':'20000','NIO_SIZE':'4096'}),
    ('udp-1p-64B',    {'NIO_KIND':'udp','NIO_PAIRS':'1','NIO_ROUNDS':'3000','NIO_SIZE':'64'}),
    ('udp-8p-64B',    {'NIO_KIND':'udp','NIO_PAIRS':'8','NIO_ROUNDS':'1500','NIO_SIZE':'64'}),
    ('fanin-16w',     {'NIO_KIND':'fanin','NIO_WORKERS':'16','NIO_ROUNDS':'200','NIO_SIZE':'8'}),
]

def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), capture_output=True, text=True, **kw)

def build(out):
    os.makedirs(out, exist_ok=True)
    sh(['bash', WT + '/tools/netbench/build_rt.sh', WT, out], check=True)
    s = sh([BIN, 'asm', BENCH])
    if s.returncode != 0:
        sys.exit('asm failed: ' + s.stderr[:400])
    with open(out + '/bench.s', 'w') as f: f.write(s.stdout)
    for v in ('base', 'new'):
        r = sh(['cc'] + LDFLAGS + [out + '/bench.s', out + '/rt_%s.o' % v, '-o', out + '/bench_' + v])
        if r.returncode != 0: sys.exit('link %s failed: %s' % (v, r.stderr[:400]))

def run_once(exe, env, m):
    e = dict(os.environ)
    e.update(env)
    e['PYADAMAS_VT_M'] = str(m)
    r = subprocess.run([exe], capture_output=True, text=True, env=e, timeout=300)
    if r.returncode != 0: return None
    d = {}
    for line in r.stdout.splitlines():
        p = line.split()
        if len(p) == 2 and p[0] in ('ops','ns','bytes','wall_ns'):
            d[p[0]] = int(p[1])
    return d if 'ns' in d else None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--runs', type=int, default=5)
    ap.add_argument('--only', default=None)
    ap.add_argument('--ms', default='1,8')
    a = ap.parse_args()
    build(a.out)
    ms = [int(x) for x in a.ms.split(',')]
    print('%-14s %5s %10s %10s %8s %12s' % ('scenario','M','base','new','speedup','metric'))
    for name, env in SCEN:
        if a.only and a.only not in name: continue
        for m in ms:
            bres, nres = [], []
            for i in range(a.runs):
                for tag, exe, acc in (('base', a.out + '/bench_base', bres), ('new', a.out + '/bench_new', nres)):
                    d = run_once(exe, env, m)
                    if d is None: sys.exit('run failed: %s %s M=%d' % (name, tag, m))
                    acc.append(d)
            def med(rs, k):
                return statistics.median([r[k] for r in rs])
            b, n = med(bres, 'ns'), med(nres, 'ns')
            if 'bytes' in bres[0]:
                metric = '%.1f MB/s -> %.1f MB/s' % (med(bres,'bytes')/b*1000.0, med(bres,'bytes')/n*1000.0)
            else:
                metric = '%.0f kops/s -> %.0f kops/s' % (med(bres,'ops')/b*1e6, med(bres,'ops')/n*1e6)
            print('%-14s %5d %10.2f %10.2f %8.2fx %s' % (name, m, b/1e6, n/1e6, b/n, metric))
            sys.stdout.flush()

if __name__ == '__main__':
    main()