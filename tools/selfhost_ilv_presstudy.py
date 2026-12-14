#!/usr/bin/env python3
# tools/selfhost_ilv_presstudy.py —— R48 ILV（version_bounds_affine）tier C 预研 harness
#
# 背景（docs/arch/102-r48-ilv-presearch.md）：tier C 第三个 pass 候选 ILV 的预研。
# 结论数据全部由本脚本复现；C++ 侧用「受控 pass 链」单 pass oracle（临时 worktree +
# 内联补丁，验证后整棵临时树删除、不提交 C++ 源码改动）：
#   mode 'i'  = 仅 version_bounds_affine_function（ILV）
#   mode 'l'  = 仅 licm_function
#   mode 'b'  = loop_bound_bce_function + dual_iv_bce_function（R22/R33 BCE）
# 组合 'li' = LICM->ILV、'lib' = LICM->ILV->BCE（与 C++ 固定 pass 相对顺序一致：
# LICM 在前，ILV 在 loop_bound_bce 之前）。
# 补丁同时改 lower.cpp：PYADAMAS_ILV_ORACLE 置位时 -O0 也走 optimize_ir，于是
# ir -O0 直接输出「-O0 降级 + 选中链」的 IR；输入 IR 与 pa canonical IR 逐字节相同
# （R47 已证），所以 oracle 输出就是 pa 端 --opt 链的逐字节参照。
#
# 判据口径（全部与 tier C 既有 harness 一致）：
#   [1] 命中扫描：canonical 387（tests/compiler/asm_cases）+ 12 基准，
#       「option 链输出 != 输入」的用例数；--corpus 加 tests/run 739。
#       ILV 单独（'i'）在 canonical/-O0 IR 上应为 0（需要 LICM 前置）；
#       'l'->'li' 的增量 = ILV 真实命中面。
#   [2] 前置链验证：pa 纯 Python opt_licm_text(input) == oracle 'l' 输出（逐字节）。
#       这条成立，'li' 才能作为 pa「LICM->ILV」的 oracle。
#   [3] A/B：对 [1] 命中的用例，构建 'l'/'li' 两份可执行文件：stdout+rc 必须
#       一致（语义），min-of-N 墙钟给收益量级。
# 说明：oracle 不跑 fold（C++ fold_all 与 pa opt_fold 非逐字节等价，见文档 §5），
# tier C 的 fold 阶段由既有 R44/R45 口径单独负责。
#
# 用法：
#   python3 tools/selfhost_ilv_presstudy.py --build-oracle        # 全量（构建 + 扫描 + A/B）
#   python3 tools/selfhost_ilv_presstudy.py --oracle PATH         # 用已构建 oracle
#   python3 tools/selfhost_ilv_presstudy.py --no-build --corpus   # 只看命中（含 tests/run 739）
# 退出码：0 数据齐全；1 口径判定失败（前置链不等 / A-B stdout 不一致）；2 环境错误。
from compiler_layout import source_path
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
L = chr(10)
SIMPLIFY_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    # R46 pymod：canonical 发射器未建模运行期类型标签，与其它 tier C harness 同口径关掉。
    'PYADAMAS_TYPE_TAGS': '0',
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；ILV/INLINE harness 对拍 .ir，显式开契约模式。
    'CANON_IR_TEXT': '1',
}
# 临时 C++ 补丁（仅存在于临时 worktree；锚点替换 + 唯一性断言，源码漂移时显式 FAIL）。
ORACLE_EDITS = [
    ('src/opt/opt.cpp',
     '#include "opt/detail.h"' + L + '#include "opt/stats.h"' + L + '#include <unordered_map>',
     '#include "opt/detail.h"' + L + '#include "opt/stats.h"' + L +
     '#include <cstdlib>' + L + '#include <string>' + L + '#include <unordered_map>'),
    ('src/opt/opt.cpp',
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + L +
     '    if (opt_level < 2) return;' + L,
     'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + L +
     '    if (opt_level < 2) return;' + L + L +
     '    // TEMP ORACLE（ilv 预研；验证后还原、不提交）：PYADAMAS_ILV_ORACLE=<mode>' + L +
     '    // 时只跑受控链（l=licm, i=ilv, b=loop_bound/dual_iv BCE），再提前返回。' + L +
     '    {' + L +
     '        const char* ilv_oracle = std::getenv("PYADAMAS_ILV_ORACLE");' + L +
     '        if (ilv_oracle != nullptr && ilv_oracle[0] != ' + chr(39) + '0' + chr(39) + ') {' + L +
     '            const std::string mode(ilv_oracle);' + L +
     '            if (mode.find(' + chr(39) + 'l' + chr(39) + ') != std::string::npos) {' + L +
     '                for (auto& fptr : m.funcs) licm_function(*fptr, m.globals.size());' + L +
     '            }' + L +
     '            if (mode.find(' + chr(39) + 'i' + chr(39) + ') != std::string::npos) {' + L +
     '                std::vector<char> si = shape_inert_functions(m);' + L +
     '                const size_t nf0 = m.funcs.size();' + L +
     '                for (size_t i = 0; i < nf0; ++i)' + L +
     '                    version_bounds_affine_function(*m.funcs[i], &si,' + L +
     '                                                   static_cast<int>(i), nullptr);' + L +
     '            }' + L +
     '            if (mode.find(' + chr(39) + 'b' + chr(39) + ') != std::string::npos) {' + L +
     '                std::vector<char> sib = shape_inert_functions(m);' + L +
     '                for (auto& fptr : m.funcs) loop_bound_bce_function(*fptr, &sib);' + L +
     '                for (auto& fptr : m.funcs) dual_iv_bce_function(*fptr, &sib);' + L +
     '            }' + L +
     '            return;' + L +
     '        }' + L +
     '    }' + L),
    ('src/lower/lower.cpp',
     '    if (res.errors.empty() && options.opt_level >= 2) {',
     '    // TEMP ORACLE（ilv 预研；验证后还原、不提交）：-O0 也走 optimize_ir。' + L +
     '    const char* ilv_oracle_env = std::getenv("PYADAMAS_ILV_ORACLE");' + L +
     '    const bool ilv_force_opt = ilv_oracle_env != nullptr && ilv_oracle_env[0] != ' +
     chr(39) + '0' + chr(39) + ';' + L +
     '    if (res.errors.empty() && (options.opt_level >= 2 || ilv_force_opt)) {'),
    ('src/lower/lower.cpp',
     '        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);',
     '        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,' + L +
     '                    options.loop_opt, options.inline_opt);'),
    # R49：C++ 内存态 vreg_ty.size() 含 lower 期「已删指令但未回收」的尾部幽灵
    # vreg（文本看不到；pa 端是 text->text，只能按「文本里出现过的最大 vreg + 1」
    # 算新 vreg 基址）。模式串含 't' 时把 vreg_ty 尾部截到文本口径，让 oracle
    # 与 pa 的 vreg 分配序逐字节可比；不含 't' 时保持原 C++ 内存态口径。
    ('src/opt/opt.cpp',
     '            const std::string mode(ilv_oracle);' + L,
     '            const std::string mode(ilv_oracle);' + L +
     '            // TEMP ORACLE（R49 ilv 实测）：文本语义 vreg_ty 截尾。' + L +
     '            if (mode.find(' + chr(39) + 't' + chr(39) + ') != std::string::npos) {' + L +
     '                for (auto& fp : m.funcs) {' + L +
     '                    IRFunction& fn_t = *fp;' + L +
     '                    int mx_t = -1;' + L +
     '                    for (const auto& bb : fn_t.blocks)' + L +
     '                        for (const auto& in : bb.insts) {' + L +
     '                            if (in.dst != kNoReg && static_cast<int>(in.dst) > mx_t)' + L +
     '                                mx_t = static_cast<int>(in.dst);' + L +
     '                            for (VReg r : {in.a, in.b, in.c})' + L +
     '                                if (r != kNoReg && static_cast<int>(r) > mx_t)' + L +
     '                                    mx_t = static_cast<int>(r);' + L +
     '                            for (VReg r : in.args)' + L +
     '                                if (r != kNoReg && static_cast<int>(r) > mx_t)' + L +
     '                                    mx_t = static_cast<int>(r);' + L +
     '                        }' + L +
     '                    if (mx_t >= 0) {' + L +
     '                        if (fn_t.vreg_ty.size() > static_cast<size_t>(mx_t) + 1)' + L +
     '                            fn_t.vreg_ty.resize(static_cast<size_t>(mx_t) + 1);' + L +
     '                        if (fn_t.vreg_nonneg.size() > static_cast<size_t>(mx_t) + 1)' + L +
     '                            fn_t.vreg_nonneg.resize(static_cast<size_t>(mx_t) + 1);' + L +
     '                    }' + L +
     '                }' + L +
     '            }' + L),
]
MODE_NAMES = {'i': 'ILV alone', 'l': 'LICM alone', 'li': 'LICM->ILV',
              'lb': 'LICM->BCE', 'lib': 'LICM->ILV->BCE'}


def say(msg):
    sys.stdout.write(msg + L)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=900, env_extra=None, capture=True):
    env = dict(os.environ)
    env.update(SIMPLIFY_ENV)
    if env_extra:
        env.update(env_extra)
    try:
        p = subprocess.run(cmd, cwd=cwd, capture_output=capture, timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr
    except (subprocess.TimeoutExpired, OSError) as e:
        return 124, b'', str(e).encode()


def build_oracle(work):
    src = os.path.join(work, 'src')
    bld = os.path.join(work, 'build')
    head = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'],
                          capture_output=True).stdout.decode().strip()
    say('[oracle] git worktree add --detach %s %s' % (src, head[:8]))
    rc, out, err = run(['git', '-C', ROOT, 'worktree', 'add', '--detach', src, head])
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
    rc, out, err = run(cm, timeout=300)
    if rc != 0:
        say('[oracle] cmake configure FAILED')
        say((err or out).decode('utf-8', 'replace')[:2000])
        return None
    jobs = str(min(32, os.cpu_count() or 8))
    say('[oracle] cmake --build -j%s ...' % jobs)
    rc, out, err = run(['cmake', '--build', bld, '-j', jobs], timeout=1800)
    if rc != 0:
        say('[oracle] build FAILED')
        say((err or out).decode('utf-8', 'replace')[-2000:])
        return None
    exe = os.path.join(bld, 'pyadamas')
    say('[oracle] OK: %s' % exe)
    return exe


def oracle_ir(oracle, src, mode):
    env_extra = {'PYADAMAS_ILV_ORACLE': mode} if mode else None
    rc, out, err = run([oracle, 'ir', '-O0', src], env_extra=env_extra, timeout=120)
    return rc, out.decode('utf-8', 'replace')


def scan_case(args):
    oracle, src = args
    res = {}
    for mode in ['', 'i', 'l', 'li', 'lib']:
        res[mode] = oracle_ir(oracle, src, mode)
    return src, res


def collect_cases(corpus):
    cases = [os.path.join(ROOT, 'tests/compiler/asm_cases', f)
             for f in sorted(os.listdir(os.path.join(ROOT, 'tests/compiler/asm_cases')))
             if f.endswith('.py')]
    bench = [os.path.join(ROOT, 'bench/compare', f)
             for f in sorted(os.listdir(os.path.join(ROOT, 'bench/compare')))
             if f.endswith('.py') and f != 'run_compare.py']
    extra = []
    if corpus:
        extra = [os.path.join(ROOT, 'tests/run', f)
                 for f in sorted(os.listdir(os.path.join(ROOT, 'tests/run')))
                 if f.endswith('.py')]
    return cases, bench, extra


def exec_ref_modules():
    ns = {}
    for f in ['ir_model.py', 'opt_fold.py', 'opt_licm.py', 'opt_bce.py']:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            exec(compile(fh.read(), f, 'exec'), ns)
    return ns


def scan(oracle, label, files, jobs):
    res = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as pool:
        for src, r in pool.map(scan_case, [(oracle, f) for f in files]):
            res[src] = r
    ok = [s for s in files if res[s][''][0] == 0]
    say('[scan] %s: baseline-ok %d/%d' % (label, len(ok), len(files)))
    changed = {}
    for mode in ['i', 'l', 'li', 'lib']:
        ch = [s for s in ok if res[s][mode][0] == 0 and res[s][mode][1] != res[s][''][1]]
        changed[mode] = ch
        say('  %-4s %-18s changed %d/%d' % (mode, MODE_NAMES[mode], len(ch), len(ok)))
    extra = [s for s in ok
             if res[s]['li'][0] == 0 and res[s]['l'][0] == 0
             and res[s]['li'][1] != res[s]['l'][1]]
    names = ', '.join(os.path.basename(s) for s in extra[:20])
    say('  l->li 增量（ILV 真实命中）%d%s' % (len(extra), '：' + names if extra else ''))
    return res, ok, extra


def premise_check(oracle, res, files):
    ns = exec_ref_modules()
    bad = []
    skipped = []
    checked = 0
    for src in files:
        base = res[src]['l'][1]
        try:
            pa = ns['opt_licm_text'](res[src][''][1])
        except Exception:  # 既有 IR 框架缺口（e.g. -O0 devirt 的 mov 不在 IR_ALL_OPS）
            skipped.append(src)
            continue
        checked += 1
        if pa != base:
            bad.append(src)
    say('[premise] pa opt_licm_text(-O0 IR) == oracle LICM 输出: %d/%d（parse-fail skip %d）%s' %
        (checked - len(bad), checked, len(skipped),
         '' if not bad else '；不等：' + ', '.join(os.path.basename(s) for s in bad[:10])))
    if skipped:
        say('[premise] skip（IR 模型缺 op，既有缺口）：' +
            ', '.join(os.path.basename(s) for s in skipped[:10]))
    return not bad


def ab_runtime(oracle, work, src, modes, runs):
    outs = {}
    stem = os.path.splitext(os.path.basename(src))[0]
    for mode in modes:
        exe = os.path.join(work, 'ab_%s_%s' % (stem, mode))
        rc, out, err = run([oracle, 'build', '--rebuild', '-O0', '-o', exe, src],
                           env_extra={'PYADAMAS_ILV_ORACLE': mode}, timeout=300)
        if rc != 0:
            say('  [A/B] build mode %s FAILED' % mode)
            return False
        outs[mode] = exe
    ref = run([outs[modes[0]]], timeout=300)
    for mode in modes[1:]:
        cur = run([outs[mode]], timeout=300)
        if cur[0] != ref[0] or cur[1] != ref[1]:
            say('  [A/B] %s: stdout+rc 不一致（%s vs %s）' % (os.path.basename(src), modes[0], mode))
            return False
    say('  [A/B] %s: 语义一致（stdout+rc）；min-of-%d 墙钟（秒）' % (os.path.basename(src), runs))
    ts = {m: [] for m in modes}
    for r in range(runs):
        order = modes if r % 2 == 0 else list(reversed(modes))
        for mode in order:
            t0 = time.monotonic()
            run([outs[mode]], timeout=300)
            ts[mode].append(time.monotonic() - t0)
    for mode in modes:
        v = sorted(ts[mode])
        say('    %-4s min %.4f  med %.4f' % (mode, v[0], v[len(v) // 2]))
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--build-oracle', action='store_true', help='临时 worktree 构建 ILV oracle')
    ap.add_argument('--oracle', default='', help='已构建的 oracle 编译器路径')
    ap.add_argument('--no-build', action='store_true', help='只看命中扫描（需 --oracle）')
    ap.add_argument('--corpus', action='store_true', help='加 tests/run 739 语料扫描')
    ap.add_argument('--jobs', type=int, default=24)
    ap.add_argument('--ab-runs', type=int, default=7)
    ap.add_argument('--keep', action='store_true', help='保留临时目录')
    args = ap.parse_args()
    work = tempfile.mkdtemp(prefix='ilv-presstudy.')
    oracle = args.oracle
    try:
        if not args.no_build:
            if args.build_oracle or not oracle:
                oracle = build_oracle(work)
                if not oracle:
                    return 2
        if not oracle or not os.access(oracle, os.X_OK):
            say('oracle 不可执行：%s' % oracle)
            return 2
        cases, bench, extra = collect_cases(args.corpus)
        all_res = {}
        pair = scan(oracle, 'canonical(387)', cases, args.jobs)
        all_res.update(pair[0])
        ok_cases, extra_cases = pair[1], pair[2]
        bench_res, bench_ok, bench_hits = scan(oracle, 'bench(12)', bench, args.jobs)
        all_res.update(bench_res)
        corpus_extra = []
        if extra:
            c_res, c_ok, c_extra = scan(oracle, 'tests/run(%d)' % len(extra), extra, args.jobs)
            all_res.update(c_res)
            corpus_extra = c_extra
        premise_ok = premise_check(oracle, all_res, ok_cases + bench_ok)
        ab_ok = True
        for src in bench_hits + corpus_extra:
            ab_ok = ab_runtime(oracle, work, src, ['l', 'li'], args.ab_runs) and ab_ok
        say('')
        say('[summary] canonical 387 ILV 增量 %d；bench 12 增量 %d；tests/run 增量 %d'
            % (len(extra_cases), len(bench_hits), len(corpus_extra)))
        say('[summary] ORACLE=%s' % oracle)
        return 0 if (premise_ok and ab_ok) else 1
    finally:
        if args.keep:
            say('[keep] %s' % work)
        else:
            run(['git', '-C', ROOT, 'worktree', 'remove', '--force', os.path.join(work, 'src')])
            run(['git', '-C', ROOT, 'worktree', 'prune'])
            shutil.rmtree(work, ignore_errors=True)


if __name__ == '__main__':
    sys.exit(main())
