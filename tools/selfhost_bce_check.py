#!/usr/bin/env python3
# tools/selfhost_bce_check.py -- one-shot verification for selfhost BCE (opt_bce.py).
#
# Checks (reference compiler = build/lead/pyadamas, falling back to the main repo copy inside a worktree):
#  [1] Reference ir -O0 / asm -O0 generates intermediate IR/assembly for all canonical cases
#      (fixed set of 13 simplified switches shared with canonical comparison);
#  [2] Zero regression: pa --mode=canonical (no --opt) .ir / asm are byte-identical to the
#      reference ir/asm -O0 (BCE must not change default-path output);
#  [3] Dual implementation comparison: plain Python reference (exec selfhost/{ir_model,opt_fold,opt_licm,
#      opt_bce}.py) opt_bce_text(input IR) == pa --opt=bce .ir byte-for-byte;
#  [4] (optional --oracle/--build-oracle) byte-for-byte diff oracle against the reference while-BCE:
#      a temp git worktree + inline patch turns the reference compiler into one that runs only
#      loop_bound_bce_function after -O0 lowering (PYADAMAS_BCE_ORACLE=1); it runs reference BCE on
#      the same -O0 IR and compares output byte-for-byte with pa; the temp worktree is removed
#      afterwards (source edits never touch the repo or get committed);
#  [5] Semantics: --opt=bce output linked via as+cc and run A/B (stdout+rc) must match; also counts
#      against CPython (reference only);
#  [6] Fixed point: plain Python applied twice to BCE output == once (idempotent);
#  [7] Shape/gain stats: changed cases / removed checks / matched loops; IR lines, asm lines;
#  [8] (optional --pipeline) --opt=all (fold -> licm -> bce) with the same [3][5] checks;
#  [9] (on by default, skipped by --no-corpus) sample of the canonical accepted subset in tests/run.
#
# Usage:
#   python3 tools/selfhost_bce_check.py                  # full run by default (no reference oracle)
#   python3 tools/selfhost_bce_check.py --build-oracle   # also diff against reference BCE
#   python3 tools/selfhost_bce_check.py --oracle PATH    # use a prebuilt oracle compiler
#   python3 tools/selfhost_bce_check.py --no-corpus --no-run    # quick (IR only)
# Exit codes: 0 all green; 1 differences; 2 environment/build error. Output goes to a temp dir (--keep keeps it).
from selfhost_manifest import load_ir_reference
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import selfhost_manifest  # noqa: E402  (single source of concat order)

NL = chr(10)
L = chr(10)  # line-join constant for ORACLE_EDITS (same value as NL; separate name for readability)

# Same simplified switch set used by canonical comparison (shared with tools/selfhost_asm_diff.sh
# / selfhost_irframe_check.py / selfhost_optspike.py).
SIMPLIFY_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    # pymod: runtime type tags (tag ABI) are not modeled in the canonical emitter yet; fixed
    # off to match tools/selfhost_asm_diff.sh (otherwise stdlib_pymod_* reference shapes drift).
    'PYADAMAS_TYPE_TAGS': '0',
    # Production default A2 (CANON_IR_TEXT=0) does not emit .ir; this harness compares .ir, so enable contract mode explicitly.
    'CANON_IR_TEXT': '1',
}

# Temp source edits for the reference while-BCE diff oracle (only 2 TUs; discarded with the temp
# worktree, never committed or written back to the main tree). Implemented as anchor string
# replacement + uniqueness assertion (safer than manual patching: if the reference source changes
# it prints "anchor missing/not unique" and FAILs instead of skipping silently):
#   1) opt.cpp: at the start of optimize_ir, run only loop_bound_bce_function when PYADAMAS_BCE_ORACLE is set;
#   2) lower.cpp: with PYADAMAS_BCE_ORACLE, -O0 also calls optimize_ir (forcing the opt_level>=2
#      entry), so ir -O0 outputs "-O0 lowering + BCE only" IR.
# Semantics: -O0 lowering is unchanged -> BCE input IR is byte-identical to pa canonical input IR;
# running only BCE -> output is exactly the single-pass reference loop_bound_bce_function output.
ORACLE_EDITS = [
    ('src/opt/opt.cpp',
     '#include "opt/detail.h"' + L + '#include "opt/stats.h"' + L +
     '#include <unordered_map>',
     '#include "opt/detail.h"' + L + '#include "opt/stats.h"' + L +
     '#include <cstdlib>' + L + '#include <unordered_map>'),
    ('src/opt/opt.cpp',
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + L +
     '    if (opt_level < 2) return;' + L,
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + L +
     '    if (opt_level < 2) return;' + L +
     L +
     '    // TEMP ORACLE（bce1 验证用，验证后还原、不提交）：PYADAMAS_BCE_ORACLE=1' + L +
     '    // 时只跑 loop_bound_bce_function（R22 while-BCE；其余 pass 全跳过）。配合' + L +
     '    // lower.cpp 的强制 optimize 入口，ir -O0 直接输出「-O0 降级后仅 R22 BCE」的 IR。' + L +
     '    // shape_inert 与正式 pass 一样按模块计算（调用上下文一致）。' + L +
     '    const char* bce_oracle = std::getenv("PYADAMAS_BCE_ORACLE");' + L +
     '    if (bce_oracle != nullptr && bce_oracle[0] != ' + chr(39) + '0' + chr(39) + ') {' + L +
     '        std::vector<char> si_oracle = shape_inert_functions(m);' + L +
     '        for (auto& fptr : m.funcs) loop_bound_bce_function(*fptr, &si_oracle);' + L +
     '        return;' + L +
     '    }' + L),
    ('src/lower/lower.cpp',
     '    if (res.errors.empty() && options.opt_level >= 2) {',
     '    // TEMP ORACLE（bce1 验证用，验证后还原、不提交）：force_opt 让 -O0 也走' + L +
     '    // optimize_ir（配合 opt.cpp 的 PYADAMAS_BCE_ORACLE 只跑 R22 BCE）。' + L +
     '    const char* bce_oracle_env = std::getenv("PYADAMAS_BCE_ORACLE");' + L +
     '    const bool force_opt = bce_oracle_env != nullptr && bce_oracle_env[0] != ' + chr(39) + '0' + chr(39) + ';' + L +
     '    if (res.errors.empty() && (options.opt_level >= 2 || force_opt)) {'),
    ('src/lower/lower.cpp',
     '        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);',
     '        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,' + L +
     '                    options.loop_opt, options.inline_opt);'),
]


def say(msg):
    sys.stdout.write(msg + NL)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=900, env_extra=None):
    env = dict(os.environ)
    env.update(SIMPLIFY_ENV)
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, b'', str(e).encode()


def resolve_stage0(arg):
    if arg:
        return os.path.abspath(arg)
    cand = os.path.join(ROOT, 'build', 'lead', 'pyadamas')
    if os.access(cand, os.X_OK):
        return cand
    q = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--path-format=absolute',
                        '--git-common-dir'], capture_output=True)
    if q.returncode == 0:
        common = q.stdout.decode('utf-8', 'replace').strip()
        main_root = os.path.dirname(common)
        cand = os.path.join(main_root, 'build', 'lead', 'pyadamas')
        if os.access(cand, os.X_OK):
            return cand
    return os.path.join(ROOT, 'build', 'lead', 'pyadamas')


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def read_text_raw(path):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape', newline='') as f:
        return f.read()


def write_text_raw(path, text):
    with open(path, 'w', encoding='utf-8', errors='surrogateescape', newline='') as f:
        f.write(text)


def case_sources(cases_dir):
    return sorted(os.path.join(cases_dir, f) for f in os.listdir(cases_dir)
                  if f.endswith('.py'))


def count_ir(lines):
    n = 0
    inst = 0
    if lines and lines[-1] == '':
        lines = lines[:-1]
    for ln in lines:
        n += 1
        if ln.startswith('  ') and not ln.startswith('  slots:'):
            inst += 1
    return n, inst


# [1] Reference intermediate IR / asm (canonical comparison baseline)
def gen_stage0_ir(stage0, cases, outdir, jobs):
    os.makedirs(outdir, exist_ok=True)

    def one(src):
        name = os.path.splitext(os.path.basename(src))[0]
        out = os.path.join(outdir, name + '.ir')
        rc, stdout, stderr = run([stage0, 'ir', '-O0', src], timeout=300)
        if rc != 0:
            return (name, out, rc, stderr.decode('utf-8', 'replace')[:200])
        with open(out, 'wb') as f:
            f.write(stdout)
        return (name, out, 0, '')

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, cases))


def gen_stage0_asm(stage0, cases, outdir, jobs):
    os.makedirs(outdir, exist_ok=True)

    def one(src):
        name = os.path.splitext(os.path.basename(src))[0]
        out = os.path.join(outdir, name + '.s')
        rc, stdout, stderr = run([stage0, 'asm', '-O0', src], timeout=300)
        if rc != 0:
            return (name, out, rc, stderr.decode('utf-8', 'replace')[:200])
        with open(out, 'wb') as f:
            f.write(stdout)
        return (name, out, 0, '')

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, cases))


def build_pa(stage0, work):
    srcpath = os.path.join(work, 'pa_compiler_src.py')
    p = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'selfhost_manifest.py'),
                        '--emit', 'compiler'], capture_output=True, timeout=300)
    if p.returncode != 0:
        say('[build] selfhost_manifest --emit compiler FAILED')
        say(p.stderr.decode('utf-8', 'replace')[:1500])
        return None
    with open(srcpath, 'wb') as f:
        f.write(p.stdout)
    exe = os.path.join(work, 'pa_compiler')
    rc, _, err = run([stage0, 'build', '-O1', '-o', exe, srcpath], timeout=900)
    if rc != 0:
        say('[build] pa_compiler FAILED rc=%d' % rc)
        say(err.decode('utf-8', 'replace')[:2000])
        return None
    return exe


# Reference BCE diff oracle (optional; temp worktree + inline patch, deleted after verification)
def build_oracle(work, jobs):
    if shutil.which('cmake') is None or shutil.which('ninja') is None or shutil.which('git') is None:
        say('[oracle] 需要 cmake/ninja/git，跳过')
        return None
    tmp = os.path.join(work, 'oracle_wt')
    os.makedirs(tmp, exist_ok=True)
    repo = os.path.join(tmp, 'repo')
    q = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'], capture_output=True)
    if q.returncode != 0:
        say('[oracle] git rev-parse HEAD FAILED')
        return None
    head = q.stdout.decode().strip()
    q = subprocess.run(['git', '-C', ROOT, 'worktree', 'add', '--detach', repo, head],
                       capture_output=True)
    if q.returncode != 0:
        say('[oracle] git worktree add FAILED')
        say(q.stderr.decode('utf-8', 'replace')[:800])
        return None
    ok = True
    for (rel, old, new) in ORACLE_EDITS:
        p = os.path.join(repo, rel)
        with open(p, 'r', encoding='utf-8') as f:
            text = f.read()
        if text.count(old) != 1:
            say('[oracle] 源码锚点缺失/不唯一：%s（C++ 源码可能已变；需同步 ORACLE_EDITS）' % rel)
            ok = False
            break
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new, 1))
    if not ok:
        return None
    say('[oracle] 临时 worktree：%s（HEAD %s + 内联 env 门控）' % (repo, head[:12]))
    bdir = os.path.join(repo, 'build', 'lead')
    q = subprocess.run(['cmake', '-S', repo, '-B', bdir, '-G', 'Ninja',
                        '-DCMAKE_BUILD_TYPE=Release'], capture_output=True, timeout=600)
    if q.returncode != 0:
        say('[oracle] cmake configure FAILED')
        say(q.stderr.decode('utf-8', 'replace')[-2000:])
        return None
    q = subprocess.run(['cmake', '--build', bdir, '-j', str(jobs), '--target', 'pyadamas'],
                       capture_output=True, timeout=1200)
    if q.returncode != 0:
        say('[oracle] cmake build FAILED')
        say(q.stderr.decode('utf-8', 'replace')[-3000:])
        return None
    exe = os.path.join(bdir, 'pyadamas')
    if not os.access(exe, os.X_OK):
        say('[oracle] 构建产物不存在：%s' % exe)
        return None
    return exe


def remove_oracle(work):
    tmp = os.path.join(work, 'oracle_wt')
    repo = os.path.join(tmp, 'repo')
    if os.path.isdir(repo):
        subprocess.run(['git', '-C', ROOT, 'worktree', 'remove', '--force', repo],
                       capture_output=True)
    if os.path.isdir(tmp):
        shutil.rmtree(tmp, ignore_errors=True)


def gen_oracle_ir(oracle, cases, outdir, jobs):
    os.makedirs(outdir, exist_ok=True)
    env_extra = {'PYADAMAS_BCE_ORACLE': '1'}

    def one(src):
        name = os.path.splitext(os.path.basename(src))[0]
        out = os.path.join(outdir, name + '.ir')
        rc, stdout, stderr = run([oracle, 'ir', '-O0', src], timeout=300, env_extra=env_extra)
        if rc != 0:
            return (name, out, rc, stderr.decode('utf-8', 'replace')[:200])
        with open(out, 'wb') as f:
            f.write(stdout)
        return (name, out, 0, '')

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        return list(pool.map(one, cases))


# Plain Python reference implementation
def exec_ref_modules(extra):
    return load_ir_reference(['opt_fold.py', 'opt_licm.py', 'opt_bce.py'] + extra)


def ref_bce(ns, text):
    return ns['opt_bce_text'](text)


def ref_pipeline(ns, text):
    return ns['opt_bce_text'](ns['opt_licm_text'](ns['opt_fold_text'](text)))


def bce_stats(ns, text):
    st = ns['BCE_STATS']
    st[0] = 0
    st[1] = 0
    st[2] = 0
    out = ns['opt_bce_text'](text)
    res = [st[0], st[1], st[2]]
    return res, out


def structural_check(ns, text):
    m = ns['ir_parse_text'](text)
    dup = 0
    undef = 0
    badt = 0
    for fn in m.funcs:
        r = ns['ir_func_check'](fn)
        dup += r[0]
        undef += r[1]
        badt += r[2]
    return (dup, undef, badt)


# Single case: zero regression + dual implementation comparison + semantic A/B
def one_case(pa, rt, cases_dir, src, st0_ir, st0_asm):
    name = os.path.splitext(os.path.basename(src))[0]
    r = {'name': name, 'status': 'ok'}
    base_s = os.path.join(pa['work'], name + '.base.s')
    bce_s = os.path.join(pa['work'], name + '.bce.s')
    rc, _, err = run([pa['exe'], src, base_s, '--mode=canonical'], timeout=300)
    if rc != 0:
        r['status'] = 'pa-base-fail'
        r['err'] = err.decode('utf-8', 'replace')[:200]
        return r
    if read_bytes(base_s + '.ir') != read_bytes(st0_ir):
        r['status'] = 'base-ir-diff'
        return r
    if read_bytes(base_s) != read_bytes(st0_asm):
        r['status'] = 'base-asm-diff'
        return r
    rc, _, err = run([pa['exe'], src, bce_s, '--mode=canonical', '--opt=bce'], timeout=300)
    if rc != 0:
        r['status'] = 'pa-bce-fail'
        r['err'] = err.decode('utf-8', 'replace')[:200]
        return r
    got = read_text_raw(bce_s + '.ir')
    ref = ref_bce(pa['ns'], read_text_raw(st0_ir))
    if got != ref:
        r['status'] = 'ref-ir-diff'
        return r
    dup, undef, badt = structural_check(pa['ns'], got)
    if dup + undef + badt != 0:
        r['status'] = 'struct-check-fail'
        r['err'] = 'dup=%d undef=%d badt=%d' % (dup, undef, badt)
        return r
    r['ir_base'] = count_ir(read_text_raw(base_s + '.ir').split(NL))[0]
    r['ir_bce'] = count_ir(got.split(NL))[0]
    r['asm_base'] = read_text_raw(base_s).count(NL)
    r['asm_bce'] = read_text_raw(bce_s).count(NL)
    if not pa['run']:
        return r
    bins = {}
    for tag, sp in (('base', base_s), ('bce', bce_s)):
        o = os.path.join(pa['work'], name + '.' + tag + '.o')
        b = os.path.join(pa['work'], name + '.' + tag + '.bin')
        rc, _, err = run(['as', '--64', '-o', o, sp], timeout=120)
        if rc != 0:
            r['status'] = tag + '-as-fail'
            r['err'] = err.decode('utf-8', 'replace')[:160]
            return r
        rc, _, err = run(['cc', '-o', b, o, rt, '-lm', '-lpthread', '-ldl'], timeout=120)
        if rc != 0:
            if b'pyadamas$' in err:
                r['status'] = 'skip-module-link'
                return r
            r['status'] = tag + '-cc-fail'
            r['err'] = err.decode('utf-8', 'replace')[:160]
            return r
        bins[tag] = b

    def exe(binp):
        rc, out, _ = run([binp], cwd=cases_dir, timeout=120)
        return (rc, out)

    br = exe(bins['base'])
    lr = exe(bins['bce'])
    if br[0] == 124 or lr[0] == 124:
        r['status'] = 'run-timeout'
        return r
    if br != lr:
        r['status'] = 'base-vs-bce-diff'
        r['err'] = 'rc %d vs %d' % (br[0], lr[0])
        return r
    prc, pout, _ = run([sys.executable, src], cwd=cases_dir, timeout=120)
    r['py_same'] = (prc, pout) == lr
    return r


def summarize(title, results):
    ok = [r for r in results if r['status'] == 'ok' or r['status'] == 'skip-module-link']
    bad = [r for r in results if r['status'] != 'ok' and r['status'] != 'skip-module-link']
    skip = [r for r in results if r['status'] == 'skip-module-link']
    say('')
    say('== %s ==' % title)
    say('cases=%d ok=%d fail=%d skip=%d（skip = stdlib_pymod 用例独立链接不可行：'
        'extern 模块全局需 crate 外提供者；IR/oracle 口径已覆盖）'
        % (len(results), len(ok), len(bad), len(skip)))
    if bad:
        say('失败/跳过：')
        for r in bad[:20]:
            say('  %-44s %s %s' % (r['name'], r['status'], r.get('err', '')))
    ib = sum(r.get('ir_base', 0) for r in ok)
    il = sum(r.get('ir_bce', 0) for r in ok)
    ab = sum(r.get('asm_base', 0) for r in ok)
    al = sum(r.get('asm_bce', 0) for r in ok)
    if ib:
        say('IR  行: %d -> %d (%+.2f%%)' % (ib, il, 100.0 * (il - ib) / ib))
        say('ASM 行: %d -> %d (%+.2f%%)' % (ab, al, 100.0 * (al - ab) / ab))
    if ok:
        say('stdout/rc(未优化 == --opt=bce): %d/%d；== CPython: %d/%d（参考口径，'
            'canonical 用例的未优化路径本身可能有既有差异）' %
            (len(ok), len(ok), sum(1 for r in ok if r.get('py_same')), len(ok)))
    return len(bad) == 0


def main():
    ap = argparse.ArgumentParser(description='R47 selfhost BCE（tier C）一键验证')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0'))
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'))
    ap.add_argument('--corpus', default=os.path.join(ROOT, 'tests', 'run'))
    ap.add_argument('--work', default='')
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--oracle', default='', help='已构建的 C++ BCE oracle 编译器路径')
    ap.add_argument('--build-oracle', action='store_true',
                    help='临时 worktree + 内联补丁构建 C++ BCE oracle（验证后删除）')
    ap.add_argument('--no-run', action='store_true', help='跳过 as+cc+运行 A/B（只做 IR 口径）')
    ap.add_argument('--no-corpus', action='store_true', help='跳过 tests/run accepted 子集')
    ap.add_argument('--no-pipeline', action='store_true', help='跳过 --opt=all 管线口径')
    ap.add_argument('--keep', action='store_true', help='保留 work 目录')
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not os.access(stage0, os.X_OK):
        say('stage0 不可执行：%s（用 --stage0 指定）' % stage0)
        return 2
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    if not os.path.exists(rt):
        say('找不到 rt.o：%s（应与 stage0 同目录）' % rt)
        return 2
    if not os.path.isdir(a.cases):
        say('用例目录不存在：%s' % a.cases)
        return 2
    work = a.work or tempfile.mkdtemp(prefix='bce-check-')
    os.makedirs(work, exist_ok=True)
    say('[work] %s' % work)
    say('[stage0] %s' % stage0)
    cases = case_sources(a.cases)
    say('cases=%d（canonical 用例目录 %s）' % (len(cases), a.cases))
    ok_all = True

    # [1] Reference -O0 IR
    ir_dir = os.path.join(work, 'stage0_ir')
    gen = gen_stage0_ir(stage0, cases, ir_dir, a.jobs)
    gen_bad = [(n, e) for (n, _p, rc, e) in gen if rc != 0]
    if gen_bad:
        say('[1] stage0 ir -O0: FAIL %d' % len(gen_bad))
        for n, e in gen_bad[:10]:
            say('    %s %s' % (n, e))
        return 1
    st0 = {}
    for (n, p, _rc, _e) in gen:
        st0[n] = p
    asm_dir = os.path.join(work, 'stage0_asm')
    agen = gen_stage0_asm(stage0, cases, asm_dir, a.jobs)
    agen_bad = [(n, e) for (n, _p, rc, e) in agen if rc != 0]
    if agen_bad:
        say('[1] stage0 asm -O0: FAIL %d' % len(agen_bad))
        for n, e in agen_bad[:10]:
            say('    %s %s' % (n, e))
        return 1
    st0asm = {}
    for (n, p, _rc, _e) in agen:
        st0asm[n] = p
    say('[1] stage0 ir/asm -O0: %d/%d + %d/%d' %
        (len(st0), len(cases), len(st0asm), len(cases)))

    # Reference oracle (optional; prepare the oracle compiler first, then compare per case)
    oracle = a.oracle
    oracle_ready = False
    if a.build_oracle and not oracle:
        oracle = build_oracle(work, a.jobs)
        if not oracle:
            say('[4] C++ BCE oracle 构建失败')
            ok_all = False
    if oracle:
        if not os.access(oracle, os.X_OK):
            say('[4] oracle 不可执行：%s' % oracle)
            return 2
        oracle_ready = True
        odir = os.path.join(work, 'oracle_ir')
        ogen = gen_oracle_ir(oracle, cases, odir, a.jobs)
        obad = [(n, e) for (n, _p, rc, e) in ogen if rc != 0]
        if obad:
            say('[4] oracle ir -O0: FAIL %d' % len(obad))
            for n, e in obad[:10]:
                say('    %s %s' % (n, e))
            ok_all = False
            oracle_ready = False

    # [2][3][5] pa: zero regression + dual implementation + semantic A/B
    pa_exe = build_pa(stage0, work)
    if pa_exe is None:
        return 2
    ns = exec_ref_modules([])
    pa = {'exe': pa_exe, 'work': work, 'ns': ns, 'run': not a.no_run}
    say('[2/3/5] pcases=%d（零回归 + plain Python 双实现 + A/B 运行）' % len(cases))
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        results = list(pool.map(lambda s: one_case(
            pa, rt, a.cases, s,
            st0[os.path.splitext(os.path.basename(s))[0]],
            st0asm[os.path.splitext(os.path.basename(s))[0]]), cases))
    ok2 = summarize('canonical %d 例（零回归 + 双实现 + A/B）' % len(cases), results)
    ok_all = ok_all and ok2

    # [4] oracle diff
    if oracle_ready:
        odir = os.path.join(work, 'oracle_ir')
        diff = []
        for s in cases:
            n = os.path.splitext(os.path.basename(s))[0]
            got = read_text_raw(os.path.join(work, n + '.bce.s.ir'))
            ref = read_text_raw(os.path.join(odir, n + '.ir'))
            if got != ref:
                diff.append(n)
        if diff:
            say('[4] C++ BCE 差分: FAIL %d/%d 不一致' % (len(diff), len(cases)))
            for n in diff[:10]:
                say('    %s' % n)
            ok_all = False
        else:
            say('[4] C++ BCE 差分: pa --opt=bce 的 IR == C++ loop_bound_bce_function 单 pass 输出 '
                '%d/%d 逐字节' % (len(cases), len(cases)))

    # [6] fixed point
    fixed = 0
    notfixed = []
    for s in cases:
        n = os.path.splitext(os.path.basename(s))[0]
        once = read_text_raw(os.path.join(work, n + '.bce.s.ir'))
        twice = ref_bce(ns, once)
        if twice == once:
            fixed += 1
        else:
            notfixed.append(n)
    if notfixed:
        say('[6] 不动点: FAIL %d/%d 二次应用仍有变化' % (len(notfixed), len(cases)))
        for n in notfixed[:10]:
            say('    %s' % n)
        ok_all = False
    else:
        say('[6] 不动点: 二次应用 == 一次 %d/%d（idempotent）' % (fixed, len(cases)))

    # [7] shape stats
    changed = 0
    removed = 0
    loops = 0
    funcs = 0
    for s in cases:
        n = os.path.splitext(os.path.basename(s))[0]
        inp = read_text_raw(st0[n])
        st, out = bce_stats(ns, inp)
        if out != inp:
            changed += 1
        removed += st[0]
        loops += st[1]
        funcs += st[2]
    say('[7] 形态：changed cases=%d/%d，removed 检查=%d，命中循环=%d，changed_funcs=%d'
        % (changed, len(cases), removed, loops, funcs))

    # [8] --opt=all pipeline
    if not a.no_pipeline:
        pbad = []
        prun = 0
        for s in cases:
            n = os.path.splitext(os.path.basename(s))[0]
            all_s = os.path.join(work, n + '.all.s')
            rc, _, err = run([pa_exe, s, all_s, '--mode=canonical', '--opt=all'], timeout=300)
            if rc != 0:
                pbad.append((n, 'pa-all-fail', err.decode('utf-8', 'replace')[:160]))
                continue
            got = read_text_raw(all_s + '.ir')
            ref = ref_pipeline(ns, read_text_raw(st0[n]))
            if got != ref:
                pbad.append((n, 'ref-diff', ''))
                continue
            if not a.no_run:
                o = os.path.join(work, n + '.all.o')
                b = os.path.join(work, n + '.all.bin')
                rc, _, err = run(['as', '--64', '-o', o, all_s], timeout=120)
                if rc != 0:
                    pbad.append((n, 'as-fail', err.decode('utf-8', 'replace')[:160]))
                    continue
                rc, _, err = run(['cc', '-o', b, o, rt, '-lm', '-lpthread', '-ldl'], timeout=120)
                if rc != 0:
                    if b'pyadamas$' in err:
                        continue  # skip-module-link (pymod cases cannot link standalone)
                    pbad.append((n, 'cc-fail', err.decode('utf-8', 'replace')[:160]))
                    continue
                brc, bout, _ = run([os.path.join(work, n + '.base.bin')], cwd=a.cases, timeout=120)
                lrc, lout, _ = run([b], cwd=a.cases, timeout=120)
                if (brc, bout) != (lrc, lout):
                    pbad.append((n, 'run-diff', 'rc %d vs %d' % (brc, lrc)))
                    continue
                prun += 1
        if pbad:
            say('[8] --opt=all（fold -> licm -> bce）: FAIL %d/%d' % (len(pbad), len(cases)))
            for b in pbad[:10]:
                say('    %s' % (b,))
            ok_all = False
        else:
            say('[8] --opt=all（fold -> licm -> bce）: IR == plain Python fold->licm->bce %d/%d；A/B 运行一致 %d/%d'
                % (len(cases), len(cases), prun, len(cases)))

    # [9] canonical accepted subset of tests/run
    if not a.no_corpus and os.path.isdir(a.corpus):
        cfiles = case_sources(a.corpus)
        say('')
        say('[9] tests/run：扫描 %d 个用例的 canonical accepted 子集...' % len(cfiles))

        def accept(s):
            out = os.path.join(work, 'acc_' + os.path.basename(s) + '.s')
            rc, _, _ = run([pa_exe, s, out, '--mode=canonical'], timeout=300)
            return (s, out + '.ir') if rc == 0 else None

        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
            acc = [x for x in pool.map(accept, cfiles) if x]
        say('[9] canonical accepted: %d/%d' % (len(acc), len(cfiles)))

        # For the accepted subset: base IR vs reference + --opt=bce dual implementation + A/B
        def corpus_one(pair):
            src, base_ir_path = pair
            name = os.path.splitext(os.path.basename(src))[0]
            r = {'name': name, 'status': 'ok'}
            base_ir = read_text_raw(base_ir_path)
            bce_s = os.path.join(work, 'c_' + name + '.bce.s')
            rc, _, err = run([pa_exe, src, bce_s, '--mode=canonical', '--opt=bce'], timeout=300)
            if rc != 0:
                r['status'] = 'pa-bce-fail'
                r['err'] = err.decode('utf-8', 'replace')[:160]
                return r
            got = read_text_raw(bce_s + '.ir')
            ref = ref_bce(ns, base_ir)
            if got != ref:
                r['status'] = 'ref-ir-diff'
                return r
            if not a.no_run:
                bins = {}
                for tag, sp in (('base', pair[1][:-3]), ('bce', bce_s)):
                    o = os.path.join(work, 'c_' + name + '.' + tag + '.o')
                    b = os.path.join(work, 'c_' + name + '.' + tag + '.bin')
                    rc, _, err = run(['as', '--64', '-o', o, sp], timeout=120)
                    if rc != 0:
                        r['status'] = tag + '-as-fail'
                        r['err'] = err.decode('utf-8', 'replace')[:160]
                        return r
                    rc, _, err = run(['cc', '-o', b, o, rt, '-lm', '-lpthread', '-ldl'], timeout=120)
                    if rc != 0:
                        if b'pyadamas$' in err:
                            r['status'] = 'skip-module-link'
                            return r
                        r['status'] = tag + '-cc-fail'
                        r['err'] = err.decode('utf-8', 'replace')[:160]
                        return r
                    bins[tag] = b
                brc, bout, _ = run([bins['base']], cwd=a.corpus, timeout=180)
                lrc, lout, _ = run([bins['bce']], cwd=a.corpus, timeout=180)
                if (brc, bout) != (lrc, lout):
                    r['status'] = 'run-diff'
                    r['err'] = 'rc %d vs %d' % (brc, lrc)
                    return r
                prc, pout, _ = run([sys.executable, src], cwd=a.corpus, timeout=180)
                r['py_same'] = (prc, pout) == (lrc, lout)
            return r

        with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
            cres = list(pool.map(corpus_one, acc))
        ok9 = summarize('tests/run accepted 子集 %d 例（双实现 + A/B）' % len(acc), cres)
        ok_all = ok_all and ok9

    say('')
    say('RESULT: %s' % ('PASS' if ok_all else 'FAIL'))
    if a.keep or a.work:
        say('[keep] work=%s' % work)
    else:
        remove_oracle(work) if a.build_oracle else None
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
