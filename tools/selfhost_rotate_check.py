#!/usr/bin/env python3
# tools/selfhost_rotate_check.py —— R57c T-OPT：循环旋转（C++ loop_rotate.cpp）一键验证
#
# 移植对象：src/opt/loop_rotate.cpp 的两个 PASS-ORDER 调度点
#   #18 rotate_loops_function         旧形状（头块 branch 目标里必须有一个是回边块 B）
#   #26 rotate_loops_relaxed_function 通用形状（PYADAMAS_LOOP_ROTATE 默认开；BCE/ILV 之后）
# pa 侧：selfhost/opt_rotate.py（rot_one_loop / rot_function 逐条移植）+ opt_pipe 两槽接线。
#
# 判据（stage0 = --stage0 或 build/stage0/pyadamas、回退 build/lead/pyadamas）：
#  [1] 构建：selfhost_manifest --emit compiler 拼接 -> stage0 编 pa_compiler（-O1）。
#  [2] 零回归（硬判据）：不加 --opt* 时 pa canonical 的 .ir == stage0 ir -O0、.s == stage0 asm -O0。
#  [3] 双实现：plain Python 参考实现（exec ir_model/ir_optmeta/opt_rotate）的
#      opt_rotate_old_text/opt_rotate_relaxed_text(输入 IR) 与 pa 编译版 --opt=rotate_old|
#      rotate_relaxed 的 .ir 对照。口径差来源 = 幽灵 vreg（C++ vreg_ty.size() 比文本最大
#      vreg 大、旋转 clone 触发新 vreg 分配时编号偏移）：plain-ref 是文本口径、pa 编译版
#      是 lower 交接口径 —— 有 oracle 时两者分别由 [4] 的 tr/tR 与 r/R 判据裁定，本项只记
#      note（不判红）；无 oracle 同样只记 note。结构自检（parse+ir_func_check）判红。
#  [4] C++ 单 pass oracle（--oracle PATH 或 --build-oracle；临时 worktree + 内联 env 门控）：
#      mode r  = rotate_loops_function（旧形状）      pa --opt=rotate_old
#      mode R  = rotate_loops_relaxed_function       pa --opt=rotate_relaxed
#      mode tr/tR = 先截 vreg_ty/vreg_nonneg 到文本口径再跑（与 plain Python 参考实现对照）
#      逐例与对应 pa 输出 IR 逐字节。
#  [5] 收益：changed cases、changed 例 IR 行数增量（两个调度点分别统计）。
#  [6] 语义 A/B：被 rotate 改写的用例，优化产物 as+cc 链接运行 stdout+rc == 未优化产物。
#  [7] M2 进度（--no-m2 跳过）：pa --opt=pipe 与 stage0 ir -O2 逐字节相同例数 + 缺口槽清单。
#
# 用法：
#   python3 tools/selfhost_rotate_check.py                  # [1][2][3][5][6][7]（无 oracle）
#   python3 tools/selfhost_rotate_check.py --oracle PATH    # 复用已构建 rotate oracle（推荐）
#   python3 tools/selfhost_rotate_check.py --build-oracle   # 临时 worktree 构建 oracle（慢；~1min）
#   python3 tools/selfhost_rotate_check.py --no-run --no-m2 # 快速（只 IR 口径）
# 退出码：0 全绿；1 有差异/失败；2 环境/构建错误。产物写临时目录（--keep 保留）。
# R57c：oracle 构建补丁只存在于临时 worktree（验证后删除、不提交）。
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

# 与 canonical 对拍同一组简化开关（selfhost_asm_diff.sh 同集）。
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
    sys.stdout.write(msg + NL)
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
    cand = [path if path else '',
            os.path.join(ROOT, 'build', 'stage0', 'pyadamas'),
            os.path.join(ROOT, 'build', 'lead', 'pyadamas')]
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
    for f in ['ir_model.py', 'ir_optmeta.py', 'opt_rotate.py']:
        path = source_path(f)
        with open(path, 'r', encoding='utf-8') as fh:
            src = fh.read()
        exec(compile(src, f, 'exec'), ns)
    return ns


# ── C++ rotate 单 pass oracle（临时 worktree + 内联 env 门控；验证后删除、不提交）──
def oracle_edits():
    tmpl = [
        'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {',
        '    if (opt_level < 2) return;',
        '',
        '    // TEMP ORACLE（T-OPT rotate R57c 验证用；验证后还原、不提交）：',
        '    // PYADAMAS_OPT_ORACLE=<mode> 只跑指定 pass（可组合）：',
        '    //   t=vreg_ty/vreg_nonneg 截到文本口径（与 inline oracle 同约定）',
        '    //   r=rotate_loops_function（#18 旧形状）；R=rotate_loops_relaxed_function（#26）',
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
        '            if (mode.find(' + Q + 'r' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) rotate_loops_function(*fptr);',
        '            }',
        '            if (mode.find(' + Q + 'R' + Q + ') != std::string::npos) {',
        '                for (auto& fptr : m.funcs) rotate_loops_relaxed_function(*fptr);',
        '            }',
        '            return;',
        '        }',
        '    }',
        '',
    ]
    old2 = ('void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' + NL + '    if (opt_level < 2) return;' + NL)
    o3 = '    if (res.errors.empty() && options.opt_level >= 2) {'
    n3 = ('    // TEMP ORACLE（T-OPT rotate R57c 验证用；验证后还原、不提交）：-O0 也走 optimize_ir。' + NL +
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
    bdir = os.path.join(work, 'oracle_build')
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
    exe = os.path.join(work, 'oracle_pyadamas')
    shutil.copy2(os.path.join(bdir, 'pyadamas'), exe)
    subprocess.run(['git', '-C', ROOT, 'worktree', 'remove', '--force', repo],
                   capture_output=True)
    say('[oracle] OK: ' + exe + '（临时 worktree 已删除）')
    return exe


# ── 单用例 ────────────────────────────────────────────────────────────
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
        return r
    r['def_ir'] = read_raw(os.path.join(d, 'def.s.ir'))
    r['def_asm'] = read_raw(os.path.join(d, 'def.s'))
    for tag, pname in [('old', 'rotate_old'), ('rel', 'rotate_relaxed')]:
        q = run([pa, src, os.path.join(d, tag + '.s'), '--mode=canonical',
                 '--opt=' + pname, '--opt-report'])
        if q.returncode == 0:
            r[tag + '_ir'] = read_raw(os.path.join(d, tag + '.s.ir'))
            r[tag + '_rep'] = q.stderr.decode('utf-8', 'replace')
        else:
            r[tag + '_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    if oracle:
        for tag, mode in [('r', 'r'), ('R', 'R'), ('tr', 'tr'), ('tR', 'tR')]:
            o = run([oracle, 'ir', '-O0', src], env_extra={'PYADAMAS_OPT_ORACLE': mode})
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
    if do_run and 'base_ir' in r and 'def_ir' in r:
        need = [('base', os.path.join(d, 'def.s'))]
        for tag in ['old', 'rel']:
            if tag + '_ir' in r and r[tag + '_ir'] != r['base_ir']:
                need.append((tag, os.path.join(d, tag + '.s')))
        if len(need) > 1:
            outs = {}
            for tag, sp in need:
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


def structural_bad(ns, text):
    try:
        m = ns['ir_parse_text'](text)
        for fn in m.funcs:
            if ns['ir_func_check'](fn) != [0, 0, 0]:
                return 'func-check'
        return ''
    except ValueError as e:
        return 'parse:' + str(e)[:80]


def main():
    ap = argparse.ArgumentParser(description='R57c T-OPT：循环旋转（C++ loop_rotate）一键验证')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0', ''))
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'))
    ap.add_argument('--work', default='')
    ap.add_argument('--jobs', type=int, default=10)
    ap.add_argument('--oracle', default=os.environ.get('PYADAMAS_ROTATE_ORACLE', ''),
                    help='已构建的 C++ rotate oracle 编译器路径（支持 r/R/tr/tR 模式）')
    ap.add_argument('--build-oracle', action='store_true',
                    help='临时 worktree + 内联补丁构建 C++ rotate oracle（验证后删除）')
    ap.add_argument('--no-run', action='store_true', help='跳过 as+cc+运行 A/B')
    ap.add_argument('--no-m2', action='store_true', help='跳过 M2 进度（pipe vs stage0 -O2）')
    ap.add_argument('--keep', action='store_true', help='保留 work 目录')
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not stage0:
        say('selfhost_rotate_check: stage0 未找到（--stage0 / build/stage0 / build/lead）')
        return 2
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    if not os.path.isfile(rt):
        say('selfhost_rotate_check: rt.o 不存在：' + rt)
        return 2
    if not os.path.isdir(a.cases):
        say('selfhost_rotate_check: cases 目录不存在：' + a.cases)
        return 2
    # oracle 是临时 worktree 产物：显式把 stdlib 指回本仓库（import/pymod 用例的解析链）。
    os.environ.setdefault('PYADAMAS_STDLIB', os.path.join(ROOT, 'stdlib'))
    work = a.work or tempfile.mkdtemp(prefix='selfhost-rotate-', dir='/tmp')
    os.makedirs(work, exist_ok=True)
    cases = sorted(os.path.join(a.cases, f) for f in os.listdir(a.cases) if f.endswith('.py'))
    say('selfhost_rotate_check: stage0=%s cases=%d work=%s' % (stage0, len(cases), work))
    pa = build_pa(stage0, work)
    if not pa:
        return 2
    oracle = a.oracle
    if a.build_oracle and not oracle:
        oracle = build_oracle(work, a.jobs)
        if not oracle:
            say('[4] oracle 构建失败')
            return 2
    if oracle and not os.access(oracle, os.X_OK):
        say('[4] oracle 不可执行：' + oracle)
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
    opt_ok = [r for r in res if 'old_ir' in r and 'rel_ir' in r]
    # [3] 双实现（plain Python vs pa 编译版）+ 结构
    dbl_note = []
    struct_bad = []
    for r in opt_ok:
        try:
            ref_old = ns['opt_rotate_old_text'](r['base_ir'].decode())
            ref_rel = ns['opt_rotate_relaxed_text'](r['base_ir'].decode())
        except ValueError as e:
            struct_bad.append((r['name'], 'ref:' + str(e)[:60]))
            continue
        for tag, ref in [('old', ref_old), ('rel', ref_rel)]:
            if ref.encode() != r[tag + '_ir']:
                dbl_note.append(r['name'] + '/' + tag)
            sb = structural_bad(ns, ref)
            if sb:
                struct_bad.append((r['name'] + '/' + tag, sb))
    say('[3] 双实现 rotate_old/relaxed 一致 %d/%d%s；结构 0 违规 %d'
        % (len(opt_ok) * 2 - len(dbl_note), len(opt_ok) * 2,
           ('（幽灵 vreg 口径差 %d 例，由 [4] tr/tR 裁定）' % len(dbl_note)) if dbl_note else '',
           len(struct_bad)))
    if struct_bad:
        ok_all = False
        for n, e in struct_bad[:6]:
            say('    FAIL %s (%s)' % (n, e))
    # [4] oracle 差分（单 pass / 截断口径）
    if oracle:
        for tag, ptag, key, label in [('r', 'old', 'old_ir', 'rotate_old'),
                                      ('R', 'rel', 'rel_ir', 'rotate_relaxed'),
                                      ('tr', 'ref', 'ref_old_ir', 'plain-ref old'),
                                      ('tR', 'ref', 'ref_rel_ir', 'plain-ref relaxed')]:
            cmp_ok = [r for r in opt_ok if 'or_' + tag in r]
            bad = []
            for r in cmp_ok:
                if ptag == 'ref':
                    try:
                        if tag == 'tr':
                            got = ns['opt_rotate_old_text'](r['base_ir'].decode()).encode()
                        else:
                            got = ns['opt_rotate_relaxed_text'](r['base_ir'].decode()).encode()
                    except ValueError:
                        bad.append(r['name'])
                        continue
                else:
                    got = r[key]
                if r['or_' + tag] != got:
                    bad.append(r['name'])
            say('[4] oracle %-2s: %-22s == C++ %d/%d 逐字节'
                % (tag, label, len(cmp_ok) - len(bad), len(cmp_ok)))
            if bad:
                ok_all = False
                for n in bad[:6]:
                    say('    FAIL ' + n)
    # [5] 收益
    for tag, label in [('old', 'rotate_old(#18)'), ('rel', 'rotate_relaxed(#26)')]:
        changed = [r for r in opt_ok if r[tag + '_ir'] != r['base_ir']]
        ib = sum(r['base_ir'].count(b'\n') for r in changed)
        ia = sum(r[tag + '_ir'].count(b'\n') for r in changed)
        say('[5] %-20s changed cases %d/%d；changed 例 IR 行 %d -> %d (%+.2f%%)'
            % (label, len(changed), len(opt_ok), ib, ia,
               100.0 * (ia - ib) / ib if ib else 0.0))
    # [6] A/B
    ab_cases = 0
    ab_bad = []
    for r in opt_ok:
        for tag in ['old', 'rel']:
            if 'ab_' + tag + '_ok' in r:
                ab_cases += 1
                if r['ab_' + tag + '_ok'] == 0:
                    ab_bad.append(r['name'] + '/' + tag)
    say('[6] 语义 A/B：rotate 优化产物 stdout+rc == 未优化 %d/%d 一致'
        % (ab_cases - len(ab_bad), ab_cases))
    if ab_bad:
        ok_all = False
        for n in ab_bad[:6]:
            say('    FAIL ' + n)
    # [7] M2 进度
    if not a.no_m2:
        m2 = [r for r in res if 'pipe_ir' in r and 'st0_o2' in r]
        m2_eq = [r for r in m2 if r['pipe_ir'] == r['st0_o2']]
        say('[7] M2 进度：pa --opt=pipe == stage0 ir -O2 逐字节 %d/%d（%.1f%%）；pipe fail-closed %d'
            % (len(m2_eq), len(m2), 100.0 * len(m2_eq) / len(m2) if m2 else 0.0,
               len([r for r in res if 'pipe_fail' in r])))
        gap = ''
        for r in m2:
            for ln in r.get('pipe_rep', '').splitlines():
                if ln.startswith('pipe_gap slots='):
                    gap = ln
                    break
            if gap:
                break
        if gap:
            say('    ' + gap)
    say('')
    say('selfhost_rotate_check: %s' % ('PASS' if ok_all else 'FAIL'))
    if not a.keep and not a.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
