#!/usr/bin/env python3
# tools/selfhost_bce_check.py —— R47 tier C：selfhost BCE（opt_bce.py）一键验证
#
# 判据（stage0 = build/lead/pyadamas，worktree 下自动回退主仓库同路径）：
#  [1] stage0 ir -O0 / asm -O0 对全部 canonical 用例生成中间 IR/汇编（固定与 canonical
#      对拍同组 13 个简化开关）；
#  [2] 零回归：pa --mode=canonical（不加 --opt）的 .ir / asm 与 stage0 ir/asm -O0
#      逐字节相同（BCE 不得改变默认路径产物）；
#  [3] 双实现对拍：plain Python 框架参考实现（exec selfhost/{ir_model,opt_fold,opt_licm,
#      opt_bce}.py）的 opt_bce_text(输入 IR) == pa --opt=bce 的 .ir 逐字节；
#  [4] （可选 --oracle/--build-oracle）与 C++ R22 while-BCE 的差分 oracle 逐字节：
#      临时 git worktree + 内联补丁把 stage0 变成「-O0 降级后只跑 loop_bound_bce_function」
#      的编译器（PYADAMAS_BCE_ORACLE=1），对同一份 -O0 IR 跑 C++ BCE，输出与 pa 逐字节
#      比对；验证后自动删临时 worktree（C++ 源码改动不落仓库、不提交）；
#  [5] 语义：--opt=bce 产物 as+cc 链接后 A/B 运行（stdout+rc）必须一致；并对 CPython
#      口径做计数（仅参考）；
#  [6] 不动点：plain Python 对 BCE 输出二次应用 == 一次（幂等）；
#  [7] 形态/收益统计：changed cases / removed 检查数 / 命中循环数；IR 行、asm 行；
#  [8] （可选 --pipeline）--opt=all（fold -> licm -> bce）同 [3][5] 口径；
#  [9] （默认开，--no-corpus 跳过）tests/run 的 canonical accepted 子集同口径抽样。
#
# 用法：
#   python3 tools/selfhost_bce_check.py                  # 默认全跑（不含 C++ oracle）
#   python3 tools/selfhost_bce_check.py --build-oracle   # 加 C++ BCE 差分对拍
#   python3 tools/selfhost_bce_check.py --oracle PATH    # 用已构建的 oracle 编译器
#   python3 tools/selfhost_bce_check.py --no-corpus --no-run    # 快速（只 IR 口径）
# 退出码：0 全绿；1 有差异；2 环境/构建错误。产物写临时目录（--keep 保留）。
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

NL = chr(10)
L = chr(10)  # ORACLE_EDITS 的拼行常量（与 NL 同值；单独命名便于阅读）

# 与 canonical 对拍同一组简化开关（tools/selfhost_asm_diff.sh / selfhost_irframe_check.py
# / selfhost_optspike.py 同集）。
SIMPLIFY_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    # R46 pymod：P2 运行期类型标签（tag ABI）尚未在 canonical 发射器建模；与
    # tools/selfhost_asm_diff.sh 同口径固定关掉（否则 stdlib_pymod_* 的 ref 形态漂移）。
    'PYADAMAS_TYPE_TAGS': '0',
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本 harness 对拍 .ir，显式开契约模式。
    'CANON_IR_TEXT': '1',
}

# C++ R22 while-BCE 差分 oracle 的临时源码改动（只改 2 个 TU；验证后随临时 worktree 一起丢弃，
# 不提交、不回写主树）。实现方式 = 锚点字符串替换 + 唯一性断言（比手工 patch 稳，
# C++ 源码若变化会打印「锚点缺失/不唯一」并 FAIL，不会静默跳过）：
#   1) opt.cpp：optimize_ir 开头按 PYADAMAS_BCE_ORACLE 只跑 loop_bound_bce_function；
#   2) lower.cpp：PYADAMAS_BCE_ORACLE 时 -O0 也调用 optimize_ir（opt_level>=2 的
#      强制入口），这样 ir -O0 输出的就是「-O0 降级 + 仅 R22 BCE」的 IR。
# 语义：-O0 降级代码不变 -> BCE 的输入 IR 与 pa canonical 的输入 IR 逐字节相同；
# 只跑 R22 BCE -> 输出的变换恰好是 C++ loop_bound_bce_function 单 pass 的输出。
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


# ── [1] stage0 中间 IR / asm（canonical 对拍基线）────────────────────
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


# ── C++ BCE 差分 oracle（可选；临时 worktree + 内联补丁，验证后删除）──────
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


# ── plain Python 框架参考实现 ──────────────────────────────────────
def exec_ref_modules(extra):
    ns = {}
    for f in ['ir_model.py', 'opt_fold.py', 'opt_licm.py', 'opt_bce.py'] + extra:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            src = fh.read()
        exec(compile(src, f, 'exec'), ns)
    return ns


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


# ── 单例：零回归 + 双实现对拍 + 语义 A/B ───────────────────────────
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

    # ── [1] stage0 -O0 IR ──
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

    # ── C++ oracle（可选，先把 oracle 编译器准备好再逐例比对）──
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

    # ── [2][3][5] pa：零回归 + 双实现 + 语义 A/B ──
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

    # ── [4] oracle 差分 ──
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

    # ── [6] 不动点 ──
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

    # ── [7] 形态统计 ──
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

    # ── [8] --opt=all 管线 ──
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
                        continue  # skip-module-link（pymod 用例独立链接不可行）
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

    # ── [9] tests/run canonical accepted 子集 ──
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

        # 对 accepted 子集：base IR 与 stage0 对照 + --opt=bce 双实现 + A/B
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
