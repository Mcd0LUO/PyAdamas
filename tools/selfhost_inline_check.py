#!/usr/bin/env python3
# tools/selfhost_inline_check.py —— R50 inline（opt_inline.py）一键验证
#
# 判据（stage0 = build/lead/pyadamas，worktree 下自动回退主仓库同路径）：
#  [1] stage0 `ir -O0` / `asm -O0` 生成 canonical 404 例中间产物（13 个简化开关，
#      与 canonical/LICM/BCE/ILV 各 harness 同口径）；
#  [2] 零回归：pa `--mode=canonical`（不加 --opt）的 .ir/asm == stage0 -O0 逐字节；
#  [3] 双实现对拍：plain Python 的 opt_inline_text(stage0 IR) == pa `--opt=inline` 的 .ir；
#  [4] C++ 受控链 oracle 差分（--oracle 或 --build-oracle）：临时 worktree + 内联补丁
#      让 stage0 的 -O0 在内存里跑 [inline#1 -> rewrite_direct_calls -> inline#2]，模式
#      "tn" 同时把 vreg_ty 尾部的「lower 期已删指令的幽灵 vreg」截到文本口径（pa 是
#      text->text，看不到它们）。逐字节比对 pa `--opt=inline` 的 .ir；
#  [5] 命中面：[base->inline] 增量（plain Python）覆盖 canonical 404 + bench 12 + tests/run；
#  [6] A/B（需 oracle）：对命中的基准构建 oracle 的 -O0 与 -O0+inline 可执行文件，
#      stdout+rc 一致 + 墙钟 min/med（ABBA，默认 7 轮）；
#  [7] pa 端自举冒烟：--opt=inline 产物 asm+链接运行 stdout/rc 与未优化一致，IR 出现
#      inline.cont / 调用点消除。
#
# 用法：
#   python3 tools/selfhost_inline_check.py                      # [1][2][3][5] 快跑（无 oracle）
#   python3 tools/selfhost_inline_check.py --oracle PATH        # + [4][6][7]
#   python3 tools/selfhost_inline_check.py --build-oracle       # 临时构建 oracle 后 + [4][6][7]
# 退出码：0 全绿；1 有差异；2 环境/构建错误。工作目录默认临时（--keep 保留）。
from compiler_layout import source_path
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import selfhost_manifest  # noqa: E402  （拼接顺序唯一来源）
# R70：CANON_IR_TEXT=1 随 pre.SIMPLIFY_ENV 传给 pa（生产默认 A2 不落 .ir；本 harness 对拍 .ir）。
import selfhost_ilv_presstudy as pre  # noqa: E402  （SIMPLIFY_ENV / oracle 构建同源）

NL = chr(10)
# opt_inline 的 pass 状态是模块级 list（pa 编译产物单线程；plain Python 参考实现同理，
# 并行调用需串行化，否则 INL_OWNED/INL_NV 互相踩）。
REF_LOCK = threading.Lock()

# 临时 C++ 补丁（仅存在于临时 worktree；锚点替换 + 唯一性断言，源码漂移时显式 FAIL）。
# 与 tools/selfhost_ilv_presstudy.py 的受控链 oracle 同思路：
#   mode 'n' = inline#1 -> rewrite_direct_calls -> inline#2（C++ 固定 pass 顺序）
#   mode 't' = 把 vreg_ty/vreg_nonneg 截到「文本里出现过的最大 vreg + 1」（幽灵 vreg）
ORACLE_EDITS = [
    ('src/opt/opt.cpp',
     '#include "opt/detail.h"' + NL + '#include "opt/stats.h"' + NL + '#include <unordered_map>',
     '#include "opt/detail.h"' + NL + '#include "opt/stats.h"' + NL +
     '#include <cstdlib>' + NL + '#include <string>' + NL + '#include <unordered_map>'),
    ('src/opt/opt.cpp',
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + NL +
     '    if (opt_level < 2) return;' + NL,
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + NL +
     '    if (opt_level < 2) return;' + NL + NL +
     '    // TEMP ORACLE（inline 预研；验证后还原、不提交）：PYADAMAS_INLINE_ORACLE=<mode>' + NL +
     '    // 时只跑受控 inline 链（n=inline#1/rewrite/inline#2），再提前返回。' + NL +
     '    {' + NL +
     '        const char* inl_oracle = std::getenv("PYADAMAS_INLINE_ORACLE");' + NL +
     '        if (inl_oracle != nullptr && inl_oracle[0] != ' + chr(39) + '0' + chr(39) + ') {' + NL +
     '            const std::string mode(inl_oracle);' + NL +
     '            if (mode.find(' + chr(39) + 't' + chr(39) + ') != std::string::npos) {' + NL +
     '                for (auto& fp : m.funcs) {' + NL +
     '                    IRFunction& fn_t = *fp;' + NL +
     '                    int mx_t = -1;' + NL +
     '                    for (const auto& bb : fn_t.blocks)' + NL +
     '                        for (const auto& in : bb.insts) {' + NL +
     '                            if (in.dst != kNoReg && static_cast<int>(in.dst) > mx_t)' + NL +
     '                                mx_t = static_cast<int>(in.dst);' + NL +
     '                            for (VReg r : {in.a, in.b, in.c})' + NL +
     '                                if (r != kNoReg && static_cast<int>(r) > mx_t)' + NL +
     '                                    mx_t = static_cast<int>(r);' + NL +
     '                            for (VReg r : in.args)' + NL +
     '                                if (r != kNoReg && static_cast<int>(r) > mx_t)' + NL +
     '                                    mx_t = static_cast<int>(r);' + NL +
     '                        }' + NL +
     '                    if (mx_t >= 0) {' + NL +
     '                        if (fn_t.vreg_ty.size() > static_cast<size_t>(mx_t) + 1)' + NL +
     '                            fn_t.vreg_ty.resize(static_cast<size_t>(mx_t) + 1);' + NL +
     '                        if (fn_t.vreg_nonneg.size() > static_cast<size_t>(mx_t) + 1)' + NL +
     '                            fn_t.vreg_nonneg.resize(static_cast<size_t>(mx_t) + 1);' + NL +
     '                    }' + NL +
     '                }' + NL +
     '            }' + NL +
     '            auto gfunc_o = collect_static_func_globals(m);' + NL +
     '            auto recursive_o = recursive_functions(m, gfunc_o);' + NL +
     '            for (size_t i = 0; i < m.funcs.size(); ++i)' + NL +
     '                inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc_o,' + NL +
     '                                         recursive_o, false);' + NL +
     '            for (auto& fptr : m.funcs)' + NL +
     '                rewrite_direct_calls(m, *fptr, gfunc_o);' + NL +
     '            for (size_t i = 0; i < m.funcs.size(); ++i)' + NL +
     '                inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc_o,' + NL +
     '                                         recursive_o, false);' + NL +
     '            return;' + NL +
     '        }' + NL +
     '    }' + NL),
    ('src/lower/lower.cpp',
     '    if (res.errors.empty() && options.opt_level >= 2) {',
     '    // TEMP ORACLE（inline 预研；验证后还原、不提交）：-O0 也走 optimize_ir。' + NL +
     '    const char* inl_oracle_env = std::getenv("PYADAMAS_INLINE_ORACLE");' + NL +
     '    const bool inl_force_opt = inl_oracle_env != nullptr && inl_oracle_env[0] != ' +
     chr(39) + '0' + chr(39) + ';' + NL +
     '    if (res.errors.empty() && (options.opt_level >= 2 || inl_force_opt)) {'),
    ('src/lower/lower.cpp',
     '        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);',
     '        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,' + NL +
     '                    options.loop_opt, options.inline_opt);'),
]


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
    p = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--git-common-dir'],
                       capture_output=True)
    if p.returncode == 0:
        common = p.stdout.decode().strip()
        main = os.path.dirname(os.path.abspath(os.path.join(ROOT, common)))
        cand2 = os.path.join(main, 'build', 'lead', 'pyadamas')
        if os.access(cand2, os.X_OK):
            return cand2
    return ''


def build_oracle(work):
    src = os.path.join(work, 'src')
    bld = os.path.join(work, 'build')
    head = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'],
                          capture_output=True).stdout.decode().strip()
    say('[oracle] git worktree add --detach %s %s' % (src, head[:8]))
    rc, out, err = pre.run(['git', '-C', ROOT, 'worktree', 'add', '--detach', src, head])
    if rc != 0:
        say(err.decode('utf-8', 'replace')[:1500])
        return None
    for rel, old, new in ORACLE_EDITS:
        p = os.path.join(src, rel)
        with open(p, 'r', encoding='utf-8') as f:
            s = f.read()
        if s.count(old) != 1:
            say('[oracle] 锚点缺失/不唯一：%s（C++ 源码已漂移，本 harness 需同步）' % rel)
            return None
        with open(p, 'w', encoding='utf-8') as f:
            f.write(s.replace(old, new))
    cc = shutil.which('ccache')
    cm = ['cmake', '-S', src, '-B', bld, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release']
    if cc:
        cm.append('-DCMAKE_CXX_COMPILER_LAUNCHER=' + cc)
    rc, out, err = pre.run(cm, timeout=300)
    if rc != 0:
        say('[oracle] cmake configure FAILED')
        say((err or out).decode('utf-8', 'replace')[:2000])
        return None
    jobs = str(min(32, os.cpu_count() or 8))
    say('[oracle] cmake --build -j%s ...' % jobs)
    rc, out, err = pre.run(['cmake', '--build', bld, '-j', jobs], timeout=1800)
    if rc != 0:
        say('[oracle] build FAILED')
        say((err or out).decode('utf-8', 'replace')[-2000:])
        return None
    exe = os.path.join(bld, 'pyadamas')
    say('[oracle] OK: %s' % exe)
    return exe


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
    for f in ['ir_model.py', 'opt_fold.py', 'opt_licm.py', 'opt_bce.py', 'opt_ilv.py',
              'opt_inline.py']:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            exec(compile(fh.read(), f, 'exec'), ns)
    return ns


def case_sources(d):
    return sorted(os.path.join(d, f) for f in os.listdir(d) if f.endswith('.py'))


def read_raw(p):
    with open(p, 'rb') as f:
        return f.read()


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
    r['base_ir'] = read_raw(bs + '.ir')
    r['base_asm'] = read_raw(bs)
    if r['base_ir'] != st0_ir:
        r['status'] = 'base-ir-diff'
        return r
    if r['base_asm'] != st0_asm:
        r['status'] = 'base-asm-diff'
        return r
    is_ = os.path.join(work, name + '.inl.s')
    q = run([pa, src, is_, '--mode=canonical', '--opt=inline'])
    if q.returncode != 0:
        r['status'] = 'pa-inline-fail'
        r['err'] = q.stderr.decode('utf-8', 'replace')[:160]
        return r
    with open(is_ + '.ir', 'rb') as f:
        got = f.read()
    r['inline_ir'] = got
    r['changed'] = 1 if got != r['base_ir'] else 0
    with REF_LOCK:
        ref = ns['opt_inline_text'](r['base_ir'].decode('utf-8', 'surrogateescape'))
    if ref.encode('utf-8', 'surrogateescape') != got:
        r['status'] = 'ref-ir-diff'
    if oracle:
        e = run([oracle, 'ir', '-O0', src], env_extra={'PYADAMAS_INLINE_ORACLE': 'tn'})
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
            with REF_LOCK:
                o = ns['opt_inline_text'](b)
        except Exception:
            return 'pa-fail'
        return 'HIT' if o != b else '-'
    with concurrent.futures.ThreadPoolExecutor(max_workers=24) as pool:
        res = list(pool.map(one, files))
    hits = [os.path.basename(f) for f, s in zip(files, res) if s == 'HIT']
    say('  %-18s [base->inline] 增量 %d/%d%s' % (label, len(hits), len(files),
        '：' + ', '.join(hits[:8]) if hits else ''))
    return hits


def ab_case(oracle, src, rounds):
    stem = os.path.splitext(os.path.basename(src))[0]
    outs = {}
    modes = [('base', None), ('inl', 'n')]
    for tag, mode in modes:
        exe = os.path.join(tempfile.gettempdir(), 'inl_ab_%s_%s' % (stem, tag))
        env_extra = {'PYADAMAS_INLINE_ORACLE': mode} if mode else None
        q = run([oracle, 'build', '--rebuild', '-O0', '-o', exe, src],
                env_extra=env_extra, timeout=600)
        if q.returncode != 0:
            say('  [A/B] %s: build %s FAILED' % (stem, tag))
            return False
        outs[tag] = exe
    a = run([outs['base']])
    b = run([outs['inl']])
    if (a.returncode, a.stdout) != (b.returncode, b.stdout):
        say('  [A/B] %s: stdout+rc 不一致' % stem)
        return False
    ts = {'base': [], 'inl': []}
    import time
    for k in range(rounds):
        order = ['base', 'inl'] if k % 2 == 0 else ['inl', 'base']
        for m in order:
            t0 = time.monotonic()
            run([outs[m]])
            ts[m].append(time.monotonic() - t0)
    va = sorted(ts['base'])
    vb = sorted(ts['inl'])
    min_a, min_b = va[0], vb[0]
    med_a, med_b = va[len(va) // 2], vb[len(vb) // 2]
    say('  [A/B] %-14s min %.4f -> %.4f (%+.1f%%)  med %.4f -> %.4f (%+.1f%%)  stdout+rc 一致'
        % (stem, min_a, min_b, 100.0 * (min_b - min_a) / min_a, med_a, med_b,
           100.0 * (med_b - med_a) / med_a))
    return True


# pa 端冒烟例：小函数调用链（单块直返 + 多块 CFG + 参数接线）覆盖两条内联路径；
# 判据：pa --opt=inline 报告 sites>=3、IR 出现 inline.cont、汇编可 as+cc 运行且
# stdout+rc == 未优化版 == CPython。
INLINE_SMOKE_SRC = (
    'def add3(a: int, b: int, c: int) -> int:' + NL +
    '    return a + b + c' + NL +
    '' + NL +
    'def pick(flag: int, x: int, y: int) -> int:' + NL +
    '    if flag:' + NL +
    '        return x' + NL +
    '    return y' + NL +
    '' + NL +
    'def main() -> int:' + NL +
    '    total: int = 0' + NL +
    '    i: int = 0' + NL +
    '    while i < 3:' + NL +
    '        total += add3(i, i + 1, pick(i, 2, 5))' + NL +
    '        i += 1' + NL +
    '    print(total)' + NL +
    '    return 0' + NL +
    '' + NL +
    'main()' + NL)


def pa_smoke(pa, stage0, work):
    src = os.path.join(work, 'inline_smoke.py')
    with open(src, 'w', encoding='utf-8') as f:
        f.write(INLINE_SMOKE_SRC)
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    bins = {}
    for tag, extra in (('base', []), ('inl', ['--opt=inline'])):
        sp = os.path.join(work, 'smoke_' + tag + '.s')
        q = run([pa, src, sp, '--mode=canonical'] + extra)
        if q.returncode != 0:
            say('[7] pa inline 冒烟: pa %s FAILED: %s' % (tag, q.stderr.decode('utf-8', 'replace')[:120]))
            return False
        if tag == 'inl':
            rep = q.stderr.decode('utf-8', 'replace')
            with open(sp + '.ir', 'r', encoding='utf-8', errors='surrogateescape', newline='') as f:
                irt = f.read()
            if 'sites=0' in rep or 'inline.cont' not in irt:
                say('[7] pa inline 冒烟: 未命中（%s）' % rep.strip()[:120])
                return False
        if not os.path.exists(rt):
            say('[7] pa inline 冒烟: 缺 rt.o（%s），跳过运行' % rt)
            return True
        ob = os.path.join(work, 'smoke_' + tag + '.o')
        bn = os.path.join(work, 'smoke_' + tag + '.bin')
        q = run(['as', '--64', '-o', ob, sp])
        if q.returncode == 0:
            q = run(['cc', '-o', bn, ob, rt, '-lm', '-lpthread', '-ldl'])
        if q.returncode != 0:
            say('[7] pa inline 冒烟: %s as/cc FAILED: %s' % (tag, q.stderr.decode('utf-8', 'replace')[:120]))
            return False
        bins[tag] = bn
    a = run([bins['base']], cwd=work)
    b = run([bins['inl']], cwd=work)
    c = run([sys.executable, src], cwd=work)
    if (a.returncode, a.stdout) != (b.returncode, b.stdout):
        say('[7] pa inline 冒烟: base vs inline stdout+rc 不一致')
        return False
    if (b.returncode, b.stdout) != (c.returncode, c.stdout):
        say('[7] pa inline 冒烟: inline vs CPython stdout+rc 不一致')
        return False
    say('[7] pa inline 冒烟: 命中 + inline.cont IR + 汇编/链接/运行一致（stdout+rc == CPython）')
    return True


def main():
    ap = argparse.ArgumentParser(description='R50 selfhost inline（tier C/D）一键验证')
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
    work = a.work or tempfile.mkdtemp(prefix='inline-check-')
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
        oracle = build_oracle(work)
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
        say('[4] C++ 受控链 oracle（inline#1/rewrite/inline#2，文本口径 vreg）：%d/%d 逐字节'
            % (len(os_) - len(od), len(os_)))
        for r in od[:10]:
            say('      oracle diff: %s' % r['name'])
    say('[5] 命中面（plain Python，[base->inline] 增量）')
    hit_scan(ns, stage0, case_sources(a.cases), 'canonical')
    bench = [p for p in case_sources(a.bench) if os.path.basename(p) != 'run_compare.py']
    bench_hits = hit_scan(ns, stage0, bench, 'bench(12)')
    corpus_extra = []
    if not a.no_corpus:
        corpus_extra = hit_scan(ns, stage0, case_sources(a.corpus), 'tests/run')
    if oracle:
        say('[6] 基准墙钟 A/B（oracle 构建 base vs inline，ABBA）')
        ab_ok = True
        for name in bench_hits:
            ab_ok = ab_case(oracle, os.path.join(a.bench, name), a.ab_runs) and ab_ok
        if not bench_hits:
            say('  （bench 无 inline 命中，跳过）')
    else:
        say('[6] 跳过墙钟 A/B（未提供 oracle；用 --oracle 或 --build-oracle）')
        ab_ok = True
    smoke_ok = pa_smoke(pa, stage0, work)
    ok = (not bad and ab_ok and smoke_ok and
          (not oracle or not [r for r in res if r.get('oracle_ok') == 0]))
    say('[summary] %s' % ('PASS' if ok else 'FAIL'))
    if not a.keep:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
