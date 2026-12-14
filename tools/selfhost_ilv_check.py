#!/usr/bin/env python3
# tools/selfhost_ilv_check.py —— R49 tier C ILV（opt_ilv.py）一键验证
#
# 判据（stage0 = build/lead/pyadamas，worktree 下自动回退主仓库同路径）：
#  [1] stage0 `ir -O0` / `asm -O0` 生成 canonical 404 例中间产物（13 个简化开关，
#      与 canonical/BCE/LICM 各 harness 同口径）；
#  [2] 零回归：pa `--mode=canonical`（不加 --opt）的 .ir/asm == stage0 -O0 逐字节；
#  [3] 双实现对拍：plain Python 的 opt_ilv_text(stage0 IR) == pa `--opt=ilv` 的 .ir；
#  [4] C++ 受控链 oracle 差分（--oracle 或 --build-oracle）：临时 worktree + 内联补丁
#      让 stage0 的 -O0 在内存里跑 [LICM -> ILV]，模式 "tli" 同时把 vreg_ty 尾部的
#      「lower 期已删指令的幽灵 vreg」截到文本口径（pa 是 text->text，看不到它们；
#      nqueens 实测差 2 个）。逐字节比对 pa `--opt=ilv` 的 .ir；
#  [5] 命中面：[l->ilv] 增量（plain Python）覆盖 canonical 404 + bench 12 + tests/run 739；
#  [6] A/B（需 oracle）：nqueens / 命中用例用 oracle 构建 [l] 与 [tli] 可执行文件，
#      stdout+rc 一致 + 墙钟 min/med（ABBA，默认 7 轮）。
#
# 用法：
#   python3 tools/selfhost_ilv_check.py                      # [1][2][5] 快跑（无 oracle）
#   python3 tools/selfhost_ilv_check.py --oracle PATH        # + [4][6]
#   python3 tools/selfhost_ilv_check.py --build-oracle       # 临时构建 oracle 后 + [4][6]
# 退出码：0 全绿；1 有差异；2 环境/构建错误。工作目录默认临时（--keep 保留）。
from compiler_layout import source_path
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import selfhost_manifest  # noqa: E402  （拼接顺序唯一来源）
# R70：CANON_IR_TEXT=1 随 pre.SIMPLIFY_ENV 传给 pa（生产默认 A2 不落 .ir；本 harness 对拍 .ir）。
import selfhost_ilv_presstudy as pre  # noqa: E402  （SIMPLIFY_ENV / oracle 构建同源）

NL = chr(10)


def say(msg):
    sys.stdout.write(msg + NL)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=300, env_extra=None):
    env = dict(os.environ)
    env.update(pre.SIMPLIFY_ENV)
    if env_extra:
        env.update(env_extra)
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=env)
    except (subprocess.TimeoutExpired, OSError) as e:
        return subprocess.CompletedProcess(cmd, 124, b'', str(e).encode())


def resolve_stage0(path):
    if path and os.access(path, os.X_OK):
        return path
    cand = os.path.join(ROOT, 'build', 'lead', 'pyadamas')
    if os.access(cand, os.X_OK):
        return cand
    # worktree 下回退主仓库同路径（git-common-dir 的父目录 = 主仓库根）。
    p = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--git-common-dir'],
                       capture_output=True)
    if p.returncode == 0:
        common = p.stdout.decode().strip()
        main = os.path.dirname(os.path.abspath(os.path.join(ROOT, common)))
        cand2 = os.path.join(main, 'build', 'lead', 'pyadamas')
        if os.access(cand2, os.X_OK):
            return cand2
    return ''


def build_pa(stage0, work):
    src = os.path.join(work, 'pa_compiler_src.py')
    p = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'selfhost_manifest.py'),
                        '--emit', 'compiler'], capture_output=True, timeout=300)
    if p.returncode != 0:
        say('[build] selfhost_manifest --emit compiler FAILED')
        return None
    with open(src, 'wb') as f:
        f.write(p.stdout)
    exe = os.path.join(work, 'pa_compiler')
    q = run([stage0, 'build', '-O1', '-o', exe, src], timeout=900)
    if q.returncode != 0:
        say('[build] pa_compiler FAILED')
        say(q.stderr.decode('utf-8', 'replace')[:1500])
        return None
    return exe


def exec_ref():
    ns = {}
    for f in ['ir_model.py', 'opt_fold.py', 'opt_licm.py', 'opt_bce.py', 'opt_ilv.py']:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            exec(compile(fh.read(), f, 'exec'), ns)
    return ns


def case_sources(d):
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.py'))


def base_ir_asm(stage0, src):
    a = run([stage0, 'ir', '-O0', src])
    b = run([stage0, 'asm', '-O0', src])
    if a.returncode != 0 or b.returncode != 0:
        return None, None
    return a.stdout, b.stdout


def one_case(args):
    pa, ns, work, src, st0_ir, st0_asm, oracle = args
    name = os.path.splitext(os.path.basename(src))[0]
    r = {'name': name, 'status': 'ok'}
    bs = os.path.join(work, name + '.base.s')
    q = run([pa, src, bs, '--mode=canonical'])
    if q.returncode != 0:
        r['status'] = 'pa-base-fail'
        return r
    with open(bs + '.ir', 'rb') as f:
        r['base_ir'] = f.read()
    with open(bs, 'rb') as f:
        r['base_asm'] = f.read()
    if r['base_ir'] != st0_ir:
        r['status'] = 'base-ir-diff'
        return r
    if r['base_asm'] != st0_asm:
        r['status'] = 'base-asm-diff'
        return r
    is_ = os.path.join(work, name + '.ilv.s')
    q = run([pa, src, is_, '--mode=canonical', '--opt=ilv'])
    if q.returncode != 0:
        r['status'] = 'pa-ilv-fail'
        r['err'] = q.stderr.decode('utf-8', 'replace')[:160]
        return r
    with open(is_ + '.ir', 'rb') as f:
        got = f.read()
    r['ilv_ir'] = got
    r['changed'] = 1 if got != r['base_ir'] else 0
    ref = ns['opt_ilv_text'](r['base_ir'].decode('utf-8', 'surrogateescape'))
    if ref.encode('utf-8', 'surrogateescape') != got:
        r['status'] = 'ref-ir-diff'
    if oracle:
        e = run([oracle, 'ir', '-O0', src], env_extra={'PYADAMAS_ILV_ORACLE': 'tli'})
        if e.returncode == 0:
            r['oracle_ok'] = 1 if e.stdout == got else 0
    return r


def hit_scan(ns, stage0, files, label):
    def one(src):
        q = run([stage0, 'ir', '-O0', src])
        if q.returncode != 0:
            return 'oracle-fail'
        b = q.stdout.decode('utf-8', 'replace')
        try:
            l = ns['opt_licm_text'](b)
            i = ns['opt_ilv_text'](b)
        except Exception:
            return 'pa-fail'
        return 'HIT' if i != l else '-'
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        res = list(pool.map(one, files))
    hits = [os.path.basename(f) for f, s in zip(files, res) if s == 'HIT']
    say('  %-18s [l->ilv] 增量 %d/%d%s' % (label, len(hits), len(files),
        '：' + ', '.join(hits[:8]) if hits else ''))
    return hits


def ab_case(oracle, src, rounds):
    stem = os.path.splitext(os.path.basename(src))[0]
    outs = {}
    for mode in ['l', 'tli']:
        exe = os.path.join(tempfile.gettempdir(), 'ilv_ab_%s_%s' % (stem, mode))
        q = run([oracle, 'build', '--rebuild', '-O0', '-o', exe, src],
                env_extra={'PYADAMAS_ILV_ORACLE': mode}, timeout=600)
        if q.returncode != 0:
            say('  [A/B] %s: build mode %s FAILED' % (stem, mode))
            return False
        outs[mode] = exe
    a = run([outs['l']])
    b = run([outs['tli']])
    if (a.returncode, a.stdout) != (b.returncode, b.stdout):
        say('  [A/B] %s: stdout+rc 不一致' % stem)
        return False
    ts = {'l': [], 'tli': []}
    import time
    for k in range(rounds):
        order = ['l', 'tli'] if k % 2 == 0 else ['tli', 'l']
        for m in order:
            t0 = time.monotonic()
            run([outs[m]])
            ts[m].append(time.monotonic() - t0)
    va = sorted(ts['l'])
    vb = sorted(ts['tli'])
    min_a, min_b = va[0], vb[0]
    med_a, med_b = va[len(va) // 2], vb[len(vb) // 2]
    say('  [A/B] %-14s min %.4f -> %.4f (%+.1f%%)  med %.4f -> %.4f (%+.1f%%)  stdout+rc 一致'
        % (stem, min_a, min_b, 100.0 * (min_b - min_a) / min_a, med_a, med_b,
           100.0 * (med_b - med_a) / med_a))
    return True


# pa 端 ILV 冒烟例（自包含）：canonical 语料 ILV 增量 0（需要 LICM 前置 + 循环体内
# 形状不变直接调用，只有 nqueens/295 形态才有），所以这里构造最小同形例：
#   * `while i < 8` 常量 bound>=8、i 单 IV；
#   * 循环体内 `rec(a,b,c,n-1)` 直接自调用（rec 只存 int 到 list[int] ⇒ shape_inert）；
#   * 三个 `list[i + n] = i/0` 检查型存储全部是候选（LICM 先把 n/基址提出）。
# 判据：pa --opt=ilv 报告 loops>=1、IR 出现 index.set.unchecked、汇编出现裸 store、
# as+cc 后可执行文件 stdout+rc == 未优化版 == CPython。
ILV_SMOKE_SRC = (
    'def rec(a: list[int], b: list[int], c: list[int], n: int) -> int:' + NL +
    '    if n == 0:' + NL +
    '        return 0' + NL +
    '    t: int = 0' + NL +
    '    i: int = 0' + NL +
    '    while i < 8:' + NL +
    '        b[i + n] = i' + NL +
    '        c[i + n] = i' + NL +
    '        a[i + n] = 0' + NL +
    '        t += rec(a, b, c, n - 1)' + NL +
    '        i += 1' + NL +
    '    return t' + NL +
    '' + NL +
    'def main() -> int:' + NL +
    '    a: list[int] = []' + NL +
    '    b: list[int] = []' + NL +
    '    c: list[int] = []' + NL +
    '    k: int = 0' + NL +
    '    while k < 32:' + NL +
    '        a.append(0)' + NL +
    '        b.append(0)' + NL +
    '        c.append(0)' + NL +
    '        k += 1' + NL +
    '    print(rec(a, b, c, 3))' + NL +
    '    print(a[0], b[3], c[4])' + NL +
    '    return 0' + NL +
    '' + NL +
    '' + NL +
    'main()' + NL)


def pa_smoke(pa, stage0, work):
    src = os.path.join(work, 'ilv_smoke.py')
    with open(src, 'w', encoding='utf-8') as f:
        f.write(ILV_SMOKE_SRC)
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    bins = {}
    for tag, extra in (('base', []), ('ilv', ['--opt=ilv'])):
        sp = os.path.join(work, 'smoke_' + tag + '.s')
        q = run([pa, src, sp, '--mode=canonical'] + extra)
        if q.returncode != 0:
            say('[7] pa ILV 冒烟: pa %s FAILED: %s' % (tag, q.stderr.decode('utf-8', 'replace')[:120]))
            return False
        if tag == 'ilv':
            rep = q.stderr.decode('utf-8', 'replace')
            with open(sp + '.ir', 'r', encoding='utf-8', errors='surrogateescape') as f:
                irt = f.read()
            if 'opt=ilv loops=0' in rep or 'loops=1' not in rep and 'loops=2' not in rep:
                say('[7] pa ILV 冒烟: 未命中（%s）' % rep.strip()[:120])
                return False
            if 'index.set.unchecked' not in irt:
                say('[7] pa ILV 冒烟: IR 无 index.set.unchecked')
                return False
        if not os.path.exists(rt):
            say('[7] pa ILV 冒烟: 缺 rt.o（%s），跳过运行' % rt)
            return True
        ob = os.path.join(work, 'smoke_' + tag + '.o')
        bn = os.path.join(work, 'smoke_' + tag + '.bin')
        q = run(['as', '--64', '-o', ob, sp])
        if q.returncode == 0:
            q = run(['cc', '-o', bn, ob, rt, '-lm', '-lpthread', '-ldl'])
        if q.returncode != 0:
            say('[7] pa ILV 冒烟: %s as/cc FAILED: %s' % (tag, q.stderr.decode('utf-8', 'replace')[:120]))
            return False
        bins[tag] = bn
    a = run([bins['base']], cwd=work)
    b = run([bins['ilv']], cwd=work)
    c = run([sys.executable, src], cwd=work)
    if (a.returncode, a.stdout) != (b.returncode, b.stdout):
        say('[7] pa ILV 冒烟: base vs ilv stdout+rc 不一致')
        return False
    if (b.returncode, b.stdout) != (c.returncode, c.stdout):
        say('[7] pa ILV 冒烟: ilv vs CPython stdout+rc 不一致')
        return False
    say('[7] pa ILV 冒烟: 命中 + unchecked IR + 汇编/链接/运行一致（stdout+rc == CPython）')
    return True


def main():
    ap = argparse.ArgumentParser(description='R49 selfhost ILV（tier C）一键验证')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0', ''))
    ap.add_argument('--oracle', default='', help='已构建的 C++ 受控链 oracle 编译器路径')
    ap.add_argument('--build-oracle', action='store_true', help='临时 worktree 构建 oracle')
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'))
    ap.add_argument('--bench', default=os.path.join(ROOT, 'bench', 'compare'))
    ap.add_argument('--corpus', default=os.path.join(ROOT, 'tests', 'run'))
    ap.add_argument('--no-corpus', action='store_true')
    ap.add_argument('--ab-runs', type=int, default=7)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--work', default='')
    ap.add_argument('--keep', action='store_true')
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not stage0:
        say('找不到 stage0 编译器（用 --stage0 指定）')
        return 2
    work = a.work or tempfile.mkdtemp(prefix='ilv-check-')
    os.makedirs(work, exist_ok=True)
    say('[work] %s' % work)
    say('[stage0] %s' % stage0)
    cases = case_sources(a.cases)
    ns = exec_ref()
    st0 = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        pairs = list(pool.map(lambda s: base_ir_asm(stage0, s), cases))
    for s, (ir, asm) in zip(cases, pairs):
        st0[s] = (ir, asm)
    ok_cases = [s for s in cases if st0[s][0] is not None]
    say('[1] stage0 ir/asm -O0: %d/%d' % (len(ok_cases), len(cases)))
    pa = build_pa(stage0, work)
    if not pa:
        return 2
    oracle = a.oracle
    if a.build_oracle and not oracle:
        say('[oracle] 临时 worktree 构建受控链 oracle ...')
        oracle = pre.build_oracle(work)
        if not oracle:
            say('[oracle] 构建失败')
            return 2
    tasks = [(pa, ns, work, s, st0[s][0], st0[s][1], oracle) for s in ok_cases]
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        res = list(pool.map(one_case, tasks))
    bad = [r for r in res if r['status'] != 'ok']
    say('[2/3] 零回归 + 双实现: %d/%d ok；fail %d' % (len(res) - len(bad), len(res), len(bad)))
    for r in bad[:10]:
        say('      %-40s %s %s' % (r['name'], r['status'], r.get('err', '')))
    if oracle:
        od = [r for r in res if r.get('oracle_ok') == 0]
        os_ = [r for r in res if 'oracle_ok' in r]
        say('[4] C++ 受控链 oracle（LICM->ILV，文本语义 vreg）：%d/%d 逐字节'
            % (len(os_) - len(od), len(os_)))
        for r in od[:10]:
            say('      oracle diff: %s' % r['name'])
    say('[5] 命中面（plain Python，[l->ilv] 增量）')
    hit_scan(ns, stage0, case_sources(a.cases), 'canonical')
    bench = [p for p in case_sources(a.bench) if os.path.basename(p) != 'run_compare.py']
    hit_scan(ns, stage0, bench, 'bench(12)')
    if not a.no_corpus:
        hit_scan(ns, stage0, case_sources(a.corpus), 'tests/run')
    if oracle:
        say('[6] nqueens 墙钟 A/B（oracle 构建 [l] vs [tli]）')
        ab_ok = ab_case(oracle, os.path.join(a.bench, 'nqueens.py'), a.ab_runs)
    else:
        say('[6] 跳过墙钟 A/B（未提供 oracle；用 --oracle 或 --build-oracle）')
        ab_ok = True
    # [7] pa 端 ILV 命中冒烟：canonical 语料里 ILV 命中 0，构造「循环体内形状不变
    #     直接自调用 + 常量 bound + 全检查型 list 存储」最小例，验证 pa 自己发射的
    #     index.set.unchecked 裸 store 可汇编/链接/运行（canonical 逐字节 oracle 口径
    #     覆盖不到这条 asm 路径）。
    smoke_ok = pa_smoke(pa, stage0, work)
    ok = (not bad and ab_ok and smoke_ok and
          (not oracle or not [r for r in res if r.get('oracle_ok') == 0]))
    say('[summary] %s' % ('PASS' if ok else 'FAIL'))
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
