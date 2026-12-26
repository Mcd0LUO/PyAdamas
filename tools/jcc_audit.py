#!/usr/bin/env python3
"""jcc_audit.py -- hot conditional branch 32B/64B boundary-crossing audit.

Background: queue_sim's sensitivity to code layout (shifting the same code over 0..63
bytes gives wall clock 1.00->1.30) is explained by "whether a conditional branch crosses
a 32B boundary / ends exactly on a 32B boundary": a non-negative linear fit over 64 offset
samples gives wall-clock ratio R^2=0.97 (Intel JCC erratum; this host is Xeon Gold 6252 =
Cascade Lake, affected by that erratum).

This tool turns the criterion into a reproducible audit: given a pyadamas-compiled
executable,
  * static mode (default): list all conditional branches crossing/landing on 32B (--align
    to change) boundaries;
  * profile mode (--profile): first collect execution counts with valgrind callgrind
    --branch-sim, reporting only "hot" crossing branches (default exec>=100000 and
    taken>=10000); used to judge whether a codegen/layout change pushes hot loops into a
    bad slot.

Usage:
  python3 tools/jcc_audit.py /tmp/qs                     # full static scan
  python3 tools/jcc_audit.py /tmp/qs --profile           # run callgrind sampling (program really runs)
  python3 tools/jcc_audit.py /tmp/qs --callgrind /tmp/cg.out
  python3 tools/jcc_audit.py /tmp/qs --profile --min-exec 100000 --min-taken 10000 --json
  python3 tools/jcc_audit.py /tmp/qs --callgrind cg.out --suggest 0x5080 0x5280
      # --suggest: search "hot loop entry padding delta" for address range [lo,hi):
      # delta in [0,64) inserts delta NOP bytes before the range start, returning the
      # minimum taken-weighted crossing count.

Exit code: 0 = no "hot and taken" crossing branch (or static mode); 1 = potential JCC erratum penalty.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys

JCC = set('ja jae jb jbe je jne jle jl jg jge jo jno js jns jp jnp jc jnc jz jnz'.split())


def disassemble(exe):
    """Return {addr: (mnemonic, length, func)}, keeping addresses ordered."""
    objdump = shutil.which('objdump')
    if objdump is None:
        raise SystemExit('jcc_audit: 需要 binutils objdump')
    out = subprocess.run([objdump, '-d', '--no-show-raw-insn', exe],
                         capture_output=True, text=True, check=True).stdout
    ins = {}
    func = '?'
    for line in out.splitlines():
        m = re.match(r'^([0-9a-f]+) <([^>]+)>:$', line)
        if m:
            func = m.group(2)
            continue
        m = re.match(r'^\s+([0-9a-f]+):\t(\S+)\s*(.*)$', line)
        if m:
            ins[int(m.group(1), 16)] = [m.group(2), None, func]
    addrs = sorted(ins)
    for i, a in enumerate(addrs):
        nxt = addrs[i + 1] if i + 1 < len(addrs) else a + 15
        ins[a][1] = nxt - a
    return ins


def violation(addr, length, align):
    """Return (kind, description); kind: None / "cross" / "end"."""
    r = addr % align
    if r + length > align:
        return "cross", "%d-byte 指令跨 %dB 边界（偏移 %d+%d>%d）" % (length, align, r, length, align)
    if (addr + length) % align == 0:
        return "end", "%d-byte 指令恰好结束在 %dB 边界" % (length, align)
    return None, ''


def parse_callgrind(path):
    """Parse jcnd=taken/exec from callgrind --dump-instr=yes output; returns {addr: (taken, exec)}."""
    recs = {}
    addr = 0
    pending = None
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.rstrip('\n')
            if line.startswith('fn='):
                addr = 0
                continue
            if line.startswith('jcnd='):
                m = re.match(r'jcnd=(\d+)/(\d+)', line)
                if m and pending is not None:
                    taken, ex = int(m.group(1)), int(m.group(2))
                    if pending not in recs or ex > recs[pending][1]:
                        recs[pending] = (taken, ex)
                continue
            if not line or line.startswith(('#', 'desc:', 'summary:', 'events:',
                                            'cfn=', 'calls=', 'cfi=', 'cob=',
                                            'fl=', 'ob=', 'fi=', 'fe=', 'part:')):
                continue
            toks = line.split()
            if not toks:
                continue
            p = toks[0]
            if p == '*':
                pass
            elif p.startswith('+'):
                addr += int(p[1:])
            elif p.startswith('-') and len(p) > 1 and p[1:].isdigit():
                addr -= int(p[1:])
            elif re.fullmatch(r'[0-9a-fx]+', p):
                addr = int(p, 16)
            else:
                continue
            pending = addr
    return recs


def run_profile(exe, out_path, env):
    valgrind = shutil.which('valgrind')
    if valgrind is None:
        raise SystemExit('jcc_audit: --profile 需要 valgrind')
    cmd = [valgrind, "--tool=callgrind", "--branch-sim=yes", "--dump-instr=yes",
           "--collect-jumps=yes", "--callgrind-out-file=" + out_path, exe]
    sys.stderr.write('jcc_audit: 剖面采集（valgrind callgrind）…\n')
    p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                       env=env)
    if p.returncode != 0:
        sys.stderr.write(p.stderr.decode('utf-8', 'replace')[-2000:])
        raise SystemExit('jcc_audit: 剖面运行失败 rc=%d' % p.returncode)


def suggest(ins, prof, lo, hi, align):
    """Hot loop entry padding delta search: inserting delta NOP bytes shifts addresses in [lo,hi) by +delta."""
    brs = []
    for a, (mn, ln, _f) in ins.items():
        if mn not in JCC or not (lo <= a < hi):
            continue
        taken = prof.get(a, (0, 0))[0]
        brs.append((a, ln, taken))
    if not brs:
        return None
    best = None
    for d in range(align):
        cost = 0
        bad = 0
        for a, ln, taken in brs:
            k, _ = violation(a + d, ln, align)
            if k:
                cost += taken if taken else 1
                bad += 1
        cand = (cost, bad, d)
        if best is None or cand < best:
            best = cand
    return {'pad': best[2], 'weighted_bad': best[0], 'branches': len(brs)}


def main():
    ap = argparse.ArgumentParser(description='热条件分支 32B/64B 边界越界审计')
    ap.add_argument('exe', help='pyadamas 编译出的可执行文件（或任意 ELF）')
    ap.add_argument('--profile', action='store_true', help='先用 valgrind callgrind 采执行次数')
    ap.add_argument('--callgrind', help='复用已有 callgrind 输出文件（不重复采样）')
    ap.add_argument('--min-exec', type=int, default=100000, help='热分支执行次数下限（默认 100000）')
    ap.add_argument('--min-taken', type=int, default=10000, help='热分支 taken 次数下限（默认 10000）')
    ap.add_argument('--align', type=int, default=32, help='边界宽度（默认 32；可传 64）')
    ap.add_argument('--suggest', nargs=2, metavar=('LO', 'HI'),
                    help='对该地址区间做入口 padding δ∈[0,align) 搜索（需剖面数据）')
    ap.add_argument('--json', action='store_true', help='输出 JSON')
    args = ap.parse_args()

    if not os.path.isfile(args.exe):
        raise SystemExit('jcc_audit: 找不到 %s' % args.exe)
    ins = disassemble(args.exe)
    prof = {}
    cg = args.callgrind
    if args.profile and not cg:
        cg = '/tmp/jcc_audit.callgrind'
        env = dict(os.environ)
        run_profile(os.path.abspath(args.exe), cg, env)
    if cg:
        prof = parse_callgrind(cg)

    rows = []
    for a in sorted(ins):
        mn, ln, fn = ins[a]
        if mn not in JCC:
            continue
        kind, why = violation(a, ln, args.align)
        taken, ex = prof.get(a, (0, 0))
        rows.append({'addr': a, 'fn': fn, 'mnemonic': mn, 'length': ln,
                     'violation': kind, 'why': why, 'taken': taken, 'exec': ex})

    if args.suggest:
        lo = int(args.suggest[0], 0)
        hi = int(args.suggest[1], 0)
        if not prof:
            raise SystemExit('jcc_audit: --suggest 需要 --profile/--callgrind 的剖面数据')
        res = suggest(ins, prof, lo, hi, args.align)
        if args.json:
            print(json.dumps({'suggest': res}, ensure_ascii=False, indent=2))
        else:
            print('区间 [%#x, %#x) 热循环入口 padding 建议：%s' % (lo, hi, res))
        return 0

    hot_bad = []
    for r in rows:
        if not r['violation']:
            continue
        if prof and (r['exec'] < args.min_exec or r['taken'] < args.min_taken):
            continue
        hot_bad.append(r)
    hot_bad.sort(key=lambda r: (-r['taken'], -r['exec'], r['addr']))

    if args.json:
        print(json.dumps({'exe': args.exe, 'align': args.align,
                          'branches': len(rows),
                          'violating_hot': hot_bad,
                          'violating_all': [r for r in rows if r['violation']]},
                         ensure_ascii=False, indent=2))
        return 1 if hot_bad else 0

    if prof:
        print('jcc_audit: %s（align=%dB，剖面：exec>=%d 且 taken>=%d 才算热）'
              % (args.exe, args.align, args.min_exec, args.min_taken))
    else:
        print('jcc_audit: %s（align=%dB，静态模式：列出全部条件分支越界）'
              % (args.exe, args.align))
    print('  条件分支总数 %d，越界 %d（其中热越界 %d）'
          % (len(rows), sum(1 for r in rows if r['violation']), len(hot_bad)))
    show = hot_bad if prof else [r for r in rows if r['violation']]
    if show:
        print()
        print('  %-14s %-8s %-5s %-8s %-10s %s'
              % ('地址', '指令', '长度', 'taken', 'exec', '函数/原因'))
        for r in show[:40]:
            print('  %#-14x %-8s %-5d %-8d %-10d %s'
                  % (r['addr'], r['mnemonic'], r['length'], r['taken'], r['exec'], r['fn']))
            if r['why']:
                print('  %-14s %s' % ('', r['why']))
        if len(show) > 40:
            print('  … 其余 %d 条省略' % (len(show) - 40))
    else:
        print('  没有发现热越界条件分支（布局对该判据是干净的）。')
    return 1 if hot_bad else 0


if __name__ == '__main__':
    sys.exit(main())
