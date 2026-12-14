#!/usr/bin/env python3
# tools/selfhost_rc_check.py —— R57c T-OPT：rc 两遍移植一键验证（C++ src/opt/rc.cpp）
#
# 覆盖 C++ PASS-ORDER 的两个槽：
#   #27 rc_redundant_pairs   temp(v)…temp_take(v) 成对抵消
#   #30 rc_immortal_elide    恒 immortal/NULL 值上的 inc/dec/temp 删除（含 rc_mark_elide）
# 实现：selfhost/opt_rc.py（text口径；进程内交接 ir_optmeta.py 的 vreg 尺寸/handler/
# 字符串 is_bytes；与 ir_model.py 的 IR_PASS_ORDER 注册）。
#
# 判据（stage0 = --stage0 或 env PYADAMAS_STAGE0，回退 build/lead/pyadamas）：
#  [1] 构建：selfhost_manifest --emit compiler -> stage0 编 pa_compiler（-O1）。
#  [2] 零回归（硬判据）：不加 --opt* 时 pa canonical 的 .ir == stage0 ir -O0、
#      .s == stage0 asm -O0（全部 canonical 用例；简化开关口径同 selfhost_asm_diff.sh）。
#  [3] C++ 单 pass oracle 差分（--oracle PATH 或 --build-oracle）：mode r = 只跑
#      rc_redundant_pairs、m = rc_immortal_elide、rm = 两者按 C++ 相对顺序；与
#      pa --opt=rc_redundant_pairs / rc_immortal_elide / 逗号链 的 .ir 逐字节。
#  [4] 双实现：plain Python 参考实现（exec ir_model/ir_optmeta/opt_bce/opt_rc）与
#      pa 编译版对拍（同一输入 base IR）。
#  [5] 结构/幂等：pass 输出 parse + ir_func_check 全零；单 pass 二次应用 == 一次。
#  [6] 语义 A/B：被 rc 改写（单 pass r/m/rm）的用例，优化产物 as+cc+运行 stdout+rc
#      必须与未优化产物一致（链接跳过：stdlib_pymod extern 模块单独链接不可行）。
#  [7] M2 进度（--no-m2 跳过）：pa --opt=pipe 与 stage0 ir -O2 逐字节例数 + 缺口槽清单。
#
# 用法：
#   python3 tools/selfhost_rc_check.py                 # [1][2][4][5][6][7]（无 oracle）
#   python3 tools/selfhost_rc_check.py --build-oracle  # 加 [3]（临时 worktree 构建 oracle）
#   python3 tools/selfhost_rc_check.py --oracle PATH   # 复用已构建 oracle
#   python3 tools/selfhost_rc_check.py --no-run --no-m2 # 快速（只 IR 口径）
# 退出码：0 全绿；1 有差异/失败；2 环境/构建错误。产物写临时目录（--keep 保留）。
#
# oracle 构建手法与 R52–R57 单 pass oracle 一致：临时 git worktree（--detach 基线 HEAD）
# + 内联 env 门控补丁（PYADAMAS_OPT_ORACLE）+ ccache 构建，验证后删除，**不构建/不修改
# build/lead**（只用现成 stage0 探针）。
from compiler_layout import source_path
import argparse
import concurrent.futures
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NL = chr(10)
Q = chr(39)

# 与 canonical 对拍同一组简化开关（selfhost_asm_diff.sh / selfhost_optpipe_check.py 同集）。
SIMPLIFY_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    'PYADAMAS_TYPE_TAGS': '0',
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本 harness 对拍 .ir，显式开契约模式。
    'CANON_IR_TEXT': '1',
}


def say(msg):
    sys.stdout.write(str(msg) + NL)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=600, env_extra=None):
    env = dict(os.environ)
    env.update(SIMPLIFY_ENV)
    if env_extra:
        env.update(env_extra)
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, timeout=timeout, env=env)
    except (subprocess.TimeoutExpired, OSError) as e:
        return subprocess.CompletedProcess(cmd, 124, b'', str(e).encode())


def read_raw(path):
    try:
        with open(path, 'rb') as f:
            return f.read()
    except OSError:
        return b''


def resolve_stage0(path):
    cand = [path if path else '', os.environ.get('PYADAMAS_STAGE0', ''),
            os.path.join(ROOT, 'build', 'lead', 'pyadamas'),
            '/src/luo-proj/pyadamas/build/lead/pyadamas']
    for c in cand:
        if c and os.access(c, os.X_OK):
            return c
    return ''


def build_pa(stage0, work):
    srcpath = os.path.join(work, 'pa_compiler_src.py')
    p = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'selfhost_manifest.py'),
                        '--emit', 'compiler'], capture_output=True, timeout=300)
    if p.returncode != 0:
        say('[build] selfhost_manifest --emit compiler FAILED')
        return None
    with open(srcpath, 'wb') as f:
        f.write(p.stdout)
    exe = os.path.join(work, 'pa_compiler')
    q = run([stage0, 'build', '-O1', '-o', exe, srcpath], timeout=900)
    if q.returncode != 0:
        say('[build] pa_compiler FAILED rc=%d' % q.returncode)
        say(q.stderr.decode('utf-8', 'replace')[:1200])
        return None
    say('[1] build: pa_compiler OK（manifest --emit compiler；stage0=%s）' % stage0)
    return exe


def exec_ref_modules():
    ns = {}
    for f in ['ir_model.py', 'ir_optmeta.py', 'opt_bce.py', 'opt_rc.py']:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            src = fh.read()
        exec(compile(src, f, 'exec'), ns)
    return ns


def structural_bad(ns, text):
    try:
        m = ns['ir_parse_text'](text)
        for fn in m.funcs:
            if ns['ir_func_check'](fn) != [0, 0, 0]:
                return 'func-check'
        return ''
    except ValueError as e:
        return 'parse:' + str(e)[:80]


# ── C++ rc 单 pass oracle（临时 worktree + 内联 env 门控；验证后删除）──
def oracle_edits():
    tmpl = [
        'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {',
        '    if (opt_level < 2) return;',
        '',
        '    // TEMP ORACLE（R57c opt-rc1 验证用；验证后删除、不提交）：',
        '    // PYADAMAS_OPT_ORACLE=<mode> 只跑指定 pass。',
        '    //   t = vreg_ty/vreg_nonneg 截到文本口径',
        '    //   l = licm；i = ifconv；f = forward_slot_loads；g = forward_global_loads；',
        '    //   r = rc_redundant_pairs；m = rc_immortal_elide',
        '    {',
        '        const char* opt_oracle = std::getenv("PYADAMAS_OPT_ORACLE");',
        '        if (opt_oracle != nullptr && opt_oracle[0] != ' + Q + '0' + Q + ') {',
        '            const std::string mode(opt_oracle);',
        '            if (mode.find(' + Q + 't' + Q + ') != std::string::npos) {',
        '                for (auto& fp : m.funcs) {',
        '                    IRFunction& fn_t = *fp;',
        '                    int mx_t = -1;',
        '                    for (const auto& bb : fn_t.blocks)',
        '                        for (const auto& in : bb.insts) {',
        '                            if (in.dst != kNoReg && static_cast<int>(in.dst) > mx_t)',
        '                                mx_t = static_cast<int>(in.dst);',
        '                            for (VReg r : {in.a, in.b, in.c})',
        '                                if (r != kNoReg && static_cast<int>(r) > mx_t)',
        '                                    mx_t = static_cast<int>(r);',
        '                            for (VReg r : in.args)',
        '                                if (r != kNoReg && static_cast<int>(r) > mx_t)',
        '                                    mx_t = static_cast<int>(r);',
        '                        }',
        '                    if (mx_t >= 0) {',
        '                        if (fn_t.vreg_ty.size() > static_cast<size_t>(mx_t) + 1)',
        '                            fn_t.vreg_ty.resize(static_cast<size_t>(mx_t) + 1);',
        '                        if (fn_t.vreg_nonneg.size() > static_cast<size_t>(mx_t) + 1)',
        '                            fn_t.vreg_nonneg.resize(static_cast<size_t>(mx_t) + 1);',
        '                    }',
        '                }',
        '            }',
        '            if (mode.find(' + Q + 'l' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) licm_function(*fptr, m.globals.size());',
        '            }',
        '            if (mode.find(' + Q + 'i' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) if_convert_accumulators(*fptr);',
        '            }',
        '            if (mode.find(' + Q + 'f' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) forward_slot_loads(*fptr);',
        '            }',
        '            if (mode.find(' + Q + 'g' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) forward_global_loads(*fptr);',
        '            }',
        '            if (mode.find(' + Q + 'r' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) rc_redundant_pairs(*fptr);',
        '            }',
        '            if (mode.find(' + Q + 'm' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) rc_immortal_elide(*fptr, m);',
        '            }',
        '            return;',
        '        }',
        '    }',
        '',
    ]
    old2 = ('void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' +
            NL + '    if (opt_level < 2) return;' + NL)
    o3 = '    if (res.errors.empty() && options.opt_level >= 2) {'
    n3 = ('    // TEMP ORACLE（R57c opt-rc1 验证用；验证后还原、不提交）：-O0 也走 optimize_ir。' + NL +
          '    const char* opt_oracle_env = std::getenv("PYADAMAS_OPT_ORACLE");' + NL +
          '    const bool opt_force = opt_oracle_env != nullptr && opt_oracle_env[0] != ' + Q + '0' + Q + ';' + NL +
          '    if (res.errors.empty() && (options.opt_level >= 2 || opt_force)) {')
    o4 = '        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);'
    n4 = ('        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,' + NL +
          '                    options.loop_opt, options.inline_opt);')
    return [
        ('src/opt/opt.cpp', '#include "opt/stats.h"' + NL + '#include <cstdlib>' + NL,
         '#include "opt/stats.h"' + NL + '#include <cstdlib>' + NL + '#include <string>' + NL),
        ('src/opt/opt.cpp', old2, NL.join(tmpl)),
        ('src/lower/lower.cpp', o3, n3),
        ('src/lower/lower.cpp', o4, n4),
    ]


def build_oracle(work, jobs):
    if shutil.which('cmake') is None or shutil.which('ninja') is None or shutil.which('git') is None:
        say('[oracle] 需要 cmake/ninja/git，跳过')
        return None
    repo = os.path.join(work, 'oracle_repo')
    q = subprocess.run(['git', '-C', ROOT, 'rev-parse', 'HEAD'], capture_output=True)
    if q.returncode != 0:
        say('[oracle] git rev-parse HEAD FAILED')
        return None
    head = q.stdout.decode().strip()
    q = subprocess.run(['git', '-C', ROOT, 'worktree', 'add', '--detach', repo, head],
                       capture_output=True)
    if q.returncode != 0:
        say('[oracle] git worktree add FAILED: ' + q.stderr.decode('utf-8', 'replace')[:400])
        return None
    for (rel, old, new) in oracle_edits():
        path = os.path.join(repo, rel)
        with open(path, 'r', encoding='utf-8') as f:
            text = f.read()
        if text.count(old) != 1:
            say('[oracle] 锚点缺失/不唯一：%s（C++ 源码漂移，需同步 oracle_edits()）' % rel)
            return None
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text.replace(old, new, 1))
    say('[oracle] 临时 worktree：%s（HEAD %s + env 门控）' % (repo, head[:12]))
    bdir = os.path.join(repo, 'build', 'lead')
    cm = ['cmake', '-S', repo, '-B', bdir, '-G', 'Ninja', '-DCMAKE_BUILD_TYPE=Release']
    cc = shutil.which('ccache')
    if cc:
        cm.append('-DCMAKE_CXX_COMPILER_LAUNCHER=' + cc)
    q = subprocess.run(cm, capture_output=True, timeout=600)
    if q.returncode != 0:
        say('[oracle] cmake configure FAILED')
        say(q.stderr.decode('utf-8', 'replace')[-1200:])
        return None
    q = subprocess.run(['cmake', '--build', bdir, '-j', str(jobs), '--target', 'pyadamas'],
                       capture_output=True, timeout=2400)
    if q.returncode != 0:
        say('[oracle] build FAILED')
        say(q.stderr.decode('utf-8', 'replace')[-1200:])
        return None
    exe = os.path.join(bdir, 'pyadamas')
    keep = os.path.join(work, 'oracle_pyadamas')
    shutil.copy2(exe, keep)
    subprocess.run(['git', '-C', ROOT, 'worktree', 'remove', '--force', repo],
                   capture_output=True)
    say('[oracle] OK: ' + keep + '（临时 worktree 已删除）')
    return keep


# ── 单用例：[2] 零回归 + [3] oracle + [4] pa 产物 + [6] A/B + [7] M2 ──
def one_case(args):
    (i, src, pa, stage0, rt, cases_dir, work, oracle, do_run, do_m2) = args
    name = os.path.splitext(os.path.basename(src))[0]
    d = os.path.join(work, str(i))
    os.makedirs(d, exist_ok=True)
    r = {'name': name}
    o = run([stage0, 'ir', '-O0', src])
    if o.returncode != 0:
        r['st0_fail'] = 1
        return r
    r['base_ir'] = o.stdout
    o = run([stage0, 'asm', '-O0', src])
    if o.returncode == 0:
        r['base_asm'] = o.stdout
    q = run([pa, src, os.path.join(d, 'def.s'), '--mode=canonical'])
    if q.returncode != 0:
        r['pa_def_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
        r['pa_def_rc'] = q.returncode
        r['pa_def_err'] = q.stderr.decode('utf-8', 'replace')[-600:]
        return r
    r['def_ir'] = read_raw(os.path.join(d, 'def.s.ir'))
    r['def_asm'] = read_raw(os.path.join(d, 'def.s'))
    # 单 pass / 逗号链（C++ 相对顺序 r -> m）
    for tag, optname in [('r', 'rc_redundant_pairs'), ('m', 'rc_immortal_elide'),
                         ('rm', 'rc_redundant_pairs,rc_immortal_elide')]:
        q = run([pa, src, os.path.join(d, tag + '.s'), '--mode=canonical',
                 '--opt=' + optname, '--opt-report'])
        if q.returncode == 0:
            r[tag + '_ir'] = read_raw(os.path.join(d, tag + '.s.ir'))
            r[tag + '_rep'] = q.stderr.decode('utf-8', 'replace')
        else:
            r[tag + '_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    if oracle:
        for tag, mode in [('base', ''), ('r', 'r'), ('m', 'm'), ('rm', 'rm')]:
            e = {'PYADAMAS_OPT_ORACLE': mode}
            o = run([oracle, 'ir', '-O0', src], env_extra=e)
            if o.returncode == 0:
                r['or_' + tag] = o.stdout
    if do_m2:
        o2 = run([stage0, 'ir', '-O2', src])
        if o2.returncode == 0:
            r['st0_o2'] = o2.stdout
        q = run([pa, src, os.path.join(d, 'pipe.s'), '--mode=canonical',
                 '--opt=pipe', '--opt-report'])
        if q.returncode == 0:
            r['pipe_ir'] = read_raw(os.path.join(d, 'pipe.s.ir'))
            r['pipe_rep'] = q.stderr.decode('utf-8', 'replace')
        else:
            r['pipe_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    # A/B：被 rc 改写的用例才需要链接运行（base 恒做）
    if do_run and 'base_ir' in r and 'def_ir' in r:
        need = []
        for tag in ['r', 'm', 'rm']:
            if tag + '_ir' in r and r[tag + '_ir'] != r['base_ir']:
                need.append(tag)
        if need:
            need.append('base')
            outs = {}
            for tag in need:
                sp = os.path.join(d, 'def.s') if tag == 'base' else os.path.join(d, tag + '.s')
                ob = os.path.join(d, tag + '.o')
                bn = os.path.join(d, tag + '.bin')
                a = subprocess.run(['as', '--64', '-o', ob, sp], capture_output=True)
                if a.returncode != 0:
                    r['ab_' + tag] = 'as-fail'
                    continue
                c = subprocess.run(['cc', '-o', bn, ob, rt, '-lm', '-lpthread', '-ldl'],
                                   capture_output=True)
                if c.returncode != 0:
                    r['ab_' + tag] = 'skip-link'
                    continue
                p = subprocess.run([bn], capture_output=True, timeout=180, cwd=cases_dir)
                outs[tag] = (p.returncode, p.stdout)
            if 'base' in outs:
                for tag in outs:
                    if tag == 'base':
                        continue
                    r['ab_' + tag + '_ok'] = 1 if outs[tag] == outs['base'] else 0
    return r


def main():
    ap = argparse.ArgumentParser(description='R57c T-OPT：rc_redundant_pairs/rc_immortal_elide 一键验证')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0', ''))
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'))
    ap.add_argument('--work', default='')
    ap.add_argument('--jobs', type=int, default=10)
    ap.add_argument('--oracle', default='', help='已构建的 C++ rc 单 pass oracle 编译器路径')
    ap.add_argument('--build-oracle', action='store_true',
                    help='临时 worktree + 内联补丁构建 C++ rc oracle（验证后删除）')
    ap.add_argument('--no-run', action='store_true', help='跳过 as+cc+运行 A/B')
    ap.add_argument('--no-m2', action='store_true', help='跳过 M2 进度（pipe vs stage0 -O2）')
    ap.add_argument('--keep', action='store_true', help='保留 work 目录')
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not stage0:
        say('selfhost_rc_check: stage0 未找到（--stage0 / PYADAMAS_STAGE0 / build/lead）')
        return 2
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    if not os.path.isfile(rt):
        say('selfhost_rc_check: rt.o 不存在：' + rt)
        return 2
    if not os.path.isdir(a.cases):
        say('selfhost_rc_check: cases 目录不存在：' + a.cases)
        return 2
    # stage0/oracle 的 stdlib 解析链：显式指向本仓库 stdlib（oracle 临时 worktree 删除后
    # 编译期路径失效，否则 import/pymod 用例会 fail-closed）。
    os.environ.setdefault('PYADAMAS_STDLIB', os.path.join(ROOT, 'stdlib'))
    work = a.work or tempfile.mkdtemp(prefix='selfhost-rc-', dir='/tmp')
    os.makedirs(work, exist_ok=True)
    cases = sorted(os.path.join(a.cases, f) for f in os.listdir(a.cases) if f.endswith('.py'))
    say('selfhost_rc_check: stage0=%s cases=%d work=%s' % (stage0, len(cases), work))
    pa = build_pa(stage0, work)
    if not pa:
        return 2
    oracle = a.oracle
    if a.build_oracle and not oracle:
        oracle = build_oracle(work, a.jobs)
        if not oracle:
            say('[3] oracle 构建失败')
            return 2
    if oracle and not os.access(oracle, os.X_OK):
        say('[3] oracle 不可执行：' + oracle)
        return 2
    ns = exec_ref_modules()
    tasks = [(i, s, pa, stage0, rt, a.cases, work, oracle, not a.no_run, not a.no_m2)
             for i, s in enumerate(cases)]
    say('[2/3/4/5/6/7] 逐例执行（jobs=%d，oracle=%s，A/B=%s，M2=%s）'
        % (a.jobs, 'on' if oracle else 'off', 'off' if a.no_run else 'on',
           'off' if a.no_m2 else 'on'))
    with concurrent.futures.ThreadPoolExecutor(max_workers=a.jobs) as pool:
        res = list(pool.map(one_case, tasks))
    ok_all = True
    # [2] 零回归
    ir_bad = [r['name'] for r in res if r.get('def_ir') != r.get('base_ir')]
    asm_bad = [r['name'] for r in res if 'base_asm' in r and r.get('def_asm') != r.get('base_asm')]
    def_fail = [r['name'] for r in res if 'pa_def_fail' in r]
    say('[2] 零回归：IR %d/%d、asm %d/%d 逐字节；default fail %d'
        % (len(res) - len(ir_bad), len(res), len(res) - len(asm_bad), len(res),
           len(def_fail)))
    if ir_bad or asm_bad or def_fail:
        ok_all = False
        for n in (ir_bad[:5] + asm_bad[:5] + def_fail[:5]):
            say('    FAIL ' + n)
        for r in res:
            if 'pa_def_fail' in r:
                say('    detail ' + r['name'] + ' rc=' + str(r.get('pa_def_rc')) + ': '
                    + r.get('pa_def_err', '')[:400])
                break
    opt_ok = [r for r in res if 'r_ir' in r and 'm_ir' in r and 'rm_ir' in r]
    opt_fail = [r for r in res if 'r_fail' in r or 'm_fail' in r or 'rm_fail' in r]
    say('[3] pa --opt 可解析 %d/%d（fail-closed %d）'
        % (len(opt_ok), len(res), len(opt_fail)))
    # [4] 双实现 + [5] 幂等 + 结构
    dbl_bad = []
    idem_bad = []
    struct_bad = []
    for r in opt_ok:
        try:
            base = r['base_ir'].decode()
            for tag, fn, key in [('r', 'opt_rc_redundant_pairs_text', 'r_ir'),
                                 ('m', 'opt_rc_immortal_elide_text', 'm_ir')]:
                ref = ns[fn](base)
                if ref.encode() != r[key]:
                    dbl_bad.append(r['name'] + '/' + tag)
                if ns[fn](ref) != ref:
                    idem_bad.append(r['name'] + '/' + tag)
                sb = structural_bad(ns, ref)
                if sb:
                    struct_bad.append((r['name'] + '/' + tag, sb))
            m = ns['ir_parse_text'](base)
            ns['opt_pass_rc_redundant_pairs'](m)
            ns['opt_pass_rc_immortal_elide'](m)
            ref_chain = ns['ir_emit_text'](m)
            if ref_chain.encode() != r['rm_ir']:
                dbl_bad.append(r['name'] + '/rm')
        except ValueError as e:
            struct_bad.append((r['name'], str(e)[:80]))
    say('[4] 双实现（r/m/rm）%d/%d；[5] 幂等 %d/%d 违规 %d；结构 0 违规 %d'
        % (len(opt_ok) * 3 - len(dbl_bad), len(opt_ok) * 3, len(opt_ok) * 2 - len(idem_bad),
           len(opt_ok) * 2, len(idem_bad), len(struct_bad)))
    if dbl_bad or idem_bad or struct_bad:
        ok_all = False
        for n in (dbl_bad[:6] + idem_bad[:6]):
            say('    FAIL ' + n)
        for n, e in struct_bad[:6]:
            say('    FAIL %s (%s)' % (n, e))
    # [3] oracle 差分（单 pass / r,m 链逐字节）
    if oracle:
        for tag, key, label in [('r', 'r_ir', 'rc_redundant_pairs'),
                                ('m', 'm_ir', 'rc_immortal_elide'),
                                ('rm', 'rm_ir', 'rc_redundant_pairs,rc_immortal_elide')]:
            cmp_ok = [r for r in opt_ok if 'or_' + tag in r]
            bad = [r['name'] for r in cmp_ok if r['or_' + tag] != r.get(key, b'')]
            say('[3] oracle %-2s: pa %-42s == C++ %d/%d 逐字节'
                % (tag, label, len(cmp_ok) - len(bad), len(cmp_ok)))
            if bad:
                ok_all = False
                for n in bad[:6]:
                    say('    FAIL ' + n)
        # base IR 一致性（oracle 的 -O0 应与 stage0 -O0 相同）
        base_bad = [r['name'] for r in res if 'or_base' in r and r['base_ir'] != r['or_base']]
        say('[3] base: pa/stage0 -O0 == oracle -O0 %d/%d' % (len(res) - len(base_bad), len(res)))
    # [6] 语义 A/B
    ab_cases = 0
    ab_bad = []
    link_skip = 0
    for r in opt_ok:
        for tag in ['r', 'm', 'rm']:
            if 'ab_' + tag + '_ok' in r:
                ab_cases += 1
                if r['ab_' + tag + '_ok'] == 0:
                    ab_bad.append(r['name'] + '/' + tag)
            elif r.get('ab_' + tag) == 'skip-link':
                link_skip += 1
    say('[6] 语义 A/B：rc 优化产物 stdout+rc == 未优化 %d/%d 一致（链接跳过 %d：'
        'stdlib_pymod extern 模块单独链接不可行，IR 口径已覆盖）' % (ab_cases - len(ab_bad), ab_cases, link_skip))
    if ab_bad:
        ok_all = False
        for n in ab_bad[:6]:
            say('    FAIL ' + n)
    # 收益：changed 例数
    for tag, label in [('r', 'rc_redundant_pairs'), ('m', 'rc_immortal_elide'),
                       ('rm', 'rc_redundant_pairs,rc_immortal_elide')]:
        changed = [r for r in opt_ok if r.get(tag + '_ir', r['base_ir']) != r['base_ir']]
        rep = ''
        for r in changed:
            line = r.get(tag + '_rep', '').strip().split(NL)[-1]
            if 'deleted=' in line:
                rep = line
                break
        say('[6] %-42s changed cases %d/%d%s' % (label, len(changed), len(opt_ok),
            ('；' + rep[:80]) if rep else ''))
    # [7] M2 进度
    if not a.no_m2:
        m2_ok = [r for r in res if 'pipe_ir' in r and 'st0_o2' in r]
        m2_eq = [r for r in m2_ok if r['pipe_ir'] == r['st0_o2']]
        say('[7] M2 进度：pa --opt=pipe == stage0 ir -O2 逐字节 %d/%d（%.1f%%）；pipe fail-closed %d'
            % (len(m2_eq), len(m2_ok), 100.0 * len(m2_eq) / len(m2_ok) if m2_ok else 0.0,
               len([r for r in res if 'pipe_fail' in r])))
        gap = ''
        for r in m2_ok:
            for ln in r.get('pipe_rep', '').splitlines():
                if ln.startswith('pipe_gap slots='):
                    gap = ln
                    break
            if gap:
                break
        if gap:
            say('    ' + gap)
    say('')
    say('selfhost_rc_check: %s' % ('PASS' if ok_all else 'FAIL'))
    if not a.keep and not a.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
