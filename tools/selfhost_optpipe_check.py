#!/usr/bin/env python3
# tools/selfhost_optpipe_check.py -- one-shot verification for the pa -O2 pipeline framework + ifconv port.
#
# Checks (reference compiler = explicit path flag or worktree reference build, falling back to build/lead/pyadamas):
#  [1] Build: concatenate with selfhost_manifest --emit compiler -> reference compiler builds pa_compiler (-O1).
#  [2] Zero regression (hard): without --opt*, pa canonical .ir == reference ir -O0 and .s ==
#      reference asm -O0 (all canonical cases; same simplified env as selfhost_asm_diff.sh).
#  [3] Dual implementation + idempotence + structure: plain Python reference (exec ir_model/opt_licm/opt_bce/
#      opt_ifconv) opt_ifconv_text(input IR) == pa --opt=ifconv .ir,
#      opt_ifconv_text(opt_licm_text(input)) == pa --opt=licm,ifconv; applying ifconv twice ==
#      once; output parses and ir_func_check is all zero (dup_def/undef_use/bad_target).
#  [4] Reference oracle diff (--oracle PATH or --build-oracle, temp worktree + inline env gate):
#      extra modes: d = run only fold_all (PYADAMAS_OPT_ORACLE_D=1; full fold sub-transform set);
#      ns = fold -> inline chain -> self_unroll (PYADAMAS_OPT_ORACLE_PIPE=ns);
#      tn = run only if_convert_accumulators (vreg_ty/vreg_nonneg clipped to text shape);
#      tln = run licm_function then ifconv (controlled chain in relative order licm#7 -> ifconv#13);
#      n = same as tn without clipping vreg_ty (quantifies the ghost-vreg numbering effect);
#      each case compares byte-for-byte with the matching pa --opt IR output.
#  [5] Semantic A/B: cases rewritten by ifconv / licm,ifconv must produce the same stdout+rc
#      after as+cc link as the unoptimized output (== CPython is reference only; the
#      unoptimized canonical path itself may already differ).
#  [6] Gains: changed cases, converted/merged counts, IR line delta.
#  [7] Parity progress (skipped by --no-m2): count of cases where pa --opt=pipe is byte-identical
#      to reference ir -O2; the gap-slot list from --opt=pipe --opt-report; --opt-level=2
#      --opt-strict must fail-closed (strict mode refuses to fake -O2 while gaps remain).
#  [8] Parity diff attribution (--m2-attr): group unequal cases from [7] by IR line-diff shape
#      (F-ir-model/F-asm-rt/L-unchecked/L-builtin-reduce/L-str-iadd-slot/L-rc-elide/
#      P-inline-envslot/P-renumber/P-structural), print per-group counts and per-case lists;
#      definitions/root causes in docs/arch/133-r60-m2-attribution.md.
#
# Usage:
#   python3 tools/selfhost_optpipe_check.py                  # [1][2][3][5][6][7] (no oracle)
#   python3 tools/selfhost_optpipe_check.py --build-oracle   # plus [4] (temp worktree build)
#   python3 tools/selfhost_optpipe_check.py --oracle PATH    # use a prebuilt oracle
#   python3 tools/selfhost_optpipe_check.py --no-run --no-m2 # quick (IR only)
#   python3 tools/selfhost_optpipe_check.py --no-run --m2-attr --m2-attr-json /tmp/m2.json
# Exit codes: 0 all green; 1 differences/failures; 2 environment/build error. Output goes to a temp dir (--keep keeps it).
from selfhost_manifest import load_ir_reference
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

# Known diff in the fold,inline,self_unroll controlled chain (not a self_unroll diff): the
# reference inline skips callees with env_slot>=0 (closures pass the environment via %r10), while
# the pa inline text layer cannot see env_slot (opt_inline.py text-layer rule 3) -> it inlines
# those closure functions. 5 capture_* cases; fix requires a third in-process lower->IR
# handoff item (env_slot), see docs/arch/127-r58-optsmall.md risk section.
KNOWN_NS_DIFF = ('capture_float', 'capture_func_value', 'capture_param',
                 'capture_shadow_param', 'capture_str')

# [8]: byte-level parity diff attribution (--m2-attr; reproducible without an oracle).
# Each case where pa --opt=pipe != reference ir -O2 is assigned to a group by IR line-diff
# shape; group names/root causes match the attribution matrix in docs/arch/133-r60-m2-attribution.md.
M2_ID_RE = None
def m2_attr_idscan(line):
    global M2_ID_RE
    import re as _re
    if M2_ID_RE is None:
        M2_ID_RE = _re.compile(r'%(\d+)|\bbb(\d+)\b|\bs(\d+)\b')
    ids = []
    out = []
    last = 0
    for m in M2_ID_RE.finditer(line):
        out.append(line[last:m.start()])
        if m.group(1) is not None:
            ids.append(('v', int(m.group(1))))
        elif m.group(2) is not None:
            ids.append(('b', int(m.group(2))))
        else:
            ids.append(('s', int(m.group(3))))
        out.append(chr(0))
        last = m.end()
    out.append(line[last:])
    return ids, ''.join(out)


def m2_attr_text(v):
    if isinstance(v, bytes):
        return v.decode('utf-8', 'replace')
    return v or ''


# Line-by-line compare: same line count, same placeholder skeleton, and a consistent bijection
# across %v/bb/slot ids -> renumbering only.
def m2_attr_renumber_only(pa_text, st_text):
    la = m2_attr_text(pa_text).split(NL)
    lb = m2_attr_text(st_text).split(NL)
    while la and la[-1] == '':
        la.pop()
    while lb and lb[-1] == '':
        lb.pop()
    if len(la) != len(lb):
        return 0
    fwd = [{}, {}, {}]
    inv = [{}, {}, {}]
    kk = {'v': 0, 'b': 1, 's': 2}
    i = 0
    while i < len(la):
        ia, sa = m2_attr_idscan(la[i])
        ib, sb = m2_attr_idscan(lb[i])
        if sa != sb or len(ia) != len(ib):
            return 0
        j = 0
        while j < len(ia):
            ka, va = ia[j]
            kb, vb = ib[j]
            if ka != kb:
                return 0
            k = kk[ka]
            if va in fwd[k] and fwd[k][va] != vb:
                return 0
            if vb in inv[k] and inv[k][vb] != va:
                return 0
            fwd[k][va] = vb
            inv[k][vb] = va
            j += 1
        i += 1
    return 1


def m2_attr_count(text, sub):
    n = 0
    at = 0
    while True:
        p = text.find(sub, at)
        if p < 0:
            return n
        n += 1
        at = p + len(sub)


def m2_attr_hint(pa_text, st_text):
    """Classify by reference -O2 lowering-time differences (these diverge before the pass chain)."""
    if m2_attr_count(st_text, 'pa_list_min_i64') > m2_attr_count(pa_text, 'pa_list_min_i64'):
        return 'L-builtin-reduce'
    if m2_attr_count(st_text, 'pa_list_max_i64') > m2_attr_count(pa_text, 'pa_list_max_i64'):
        return 'L-builtin-reduce'
    if m2_attr_count(st_text, 'pa_str_iadd_slot') > m2_attr_count(pa_text, 'pa_str_iadd_slot'):
        return 'L-str-iadd-slot'
    rc_pa = (m2_attr_count(pa_text, 'pa_rc_inc(') + m2_attr_count(pa_text, 'pa_rc_dec('))
    rc_st = (m2_attr_count(st_text, 'pa_rc_inc(') + m2_attr_count(st_text, 'pa_rc_dec('))
    if rc_pa > rc_st:
        return 'L-rc-elide'
    if (m2_attr_count(st_text, 'index.get.unchecked') !=
            m2_attr_count(pa_text, 'index.get.unchecked')):
        return 'L-unchecked'
    return ''


def m2_attr_classify(name, pipe_ir, st0_ir, pipe_err):
    """Return (group name, detail). pipe_ir None = pipe fail-closed."""
    if pipe_ir is None:
        e = m2_attr_text(pipe_err).strip()
        if 'unsupported call.rt' in e:
            return 'F-asm-rt', e[:100]
        if 'unknown IR op' in e:
            return 'F-ir-model', e[:100]
        return 'F-other', e[:100]
    pa_text = m2_attr_text(pipe_ir)
    st_text = m2_attr_text(st0_ir)
    if pa_text == st_text:
        return 'EQUAL', ''
    if name in KNOWN_NS_DIFF:
        return 'P-inline-envslot', 'inline env_slot 文本不可见（已知）'
    hint = m2_attr_hint(pa_text, st_text)
    if hint != '':
        return hint, ''
    if m2_attr_renumber_only(pa_text, st_text):
        return 'P-renumber', ''
    return 'P-structural', ''


# Same simplified switch set used by canonical comparison (shared with selfhost_asm_diff.sh / selfhost_bce_check.py).
SIMPLIFY_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    'PYADAMAS_TYPE_TAGS': '0',
    # Production default A2 (CANON_IR_TEXT=0) does not emit .ir; this harness compares .ir, so enable contract mode explicitly.
    'CANON_IR_TEXT': '1',
}


def say(msg):
    sys.stdout.write(msg + NL)
    sys.stdout.flush()


def run(cmd, cwd=None, timeout=300, env_extra=None):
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
    return load_ir_reference(['ir_optmeta.py', 'opt_licm.py', 'opt_bce.py', 'opt_ifconv.py'])


def structural_bad(ns, text):
    try:
        m = ns['ir_parse_text'](text)
        for fn in m.funcs:
            if ns['ir_func_check'](fn) != [0, 0, 0]:
                return 'func-check'
        return ''
    except ValueError as e:
        return 'parse:' + str(e)[:80]


# Reference ifconv diff oracle (temp worktree + inline env gate; deleted after verification, never committed).
def oracle_edits():
    tmpl = [
        'void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {',
        '    if (opt_level < 2) return;',
        '',
        '    // TEMP ORACLE（optpipe R56/R57 验证用；验证后还原、不提交）：',
        '    // PYADAMAS_OPT_ORACLE=<mode> 时只跑指定 pass（可组合）+ 可选文本 vreg 截断。',
        '    //   t = vreg_ty/vreg_nonneg 截到文本口径（与 inline oracle 同约定）',
        '    //   l = licm_function（相对顺序 licm#7）',
        '    //   i = if_convert_accumulators（#13/#16）；f = forward_slot_loads（#8/#19）；',
        '    //   g = forward_global_loads（#10）',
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
        '            // R58：n = inline#1 -> rewrite_direct_calls -> inline#2（受控链）。',
        '            if (mode.find(' + Q + 'n' + Q + ') != std::string::npos) {',
        '                auto gfunc_o = collect_static_func_globals(m);',
        '                auto recursive_o = recursive_functions(m, gfunc_o);',
        '                for (size_t i = 0; i < m.funcs.size(); ++i)',
        '                    inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc_o,',
        '                                             recursive_o, false);',
        '                for (auto& fptr : m.funcs)',
        '                    rewrite_direct_calls(m, *fptr, gfunc_o);',
        '                for (size_t i = 0; i < m.funcs.size(); ++i)',
        '                    inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gfunc_o,',
        '                                             recursive_o, false);',
        '            }',
        '            // R58：s = self_unroll（layer 1 命中后按默认 2 层继续）。',
        '            if (mode.find(' + Q + 's' + Q + ') != std::string::npos) {',
        '                const int layers_o = self_unroll_layers();',
        '                for (size_t i = 0; i < m.funcs.size(); ++i) {',
        '                    if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), 1)) continue;',
        '                    for (int layer = 2; layer <= layers_o; ++layer)',
        '                        if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), layer))',
        '                            break;',
        '                }',
        '            }',
        '            return;',
        '        }',
        '    }',
        '',
    ]
    old2 = ('void optimize_ir(IRModule& m, int opt_level, int loop_opt, bool inline_opt) {' +
            NL + '    if (opt_level < 2) return;' + NL)
    o3 = '    if (res.errors.empty() && options.opt_level >= 2) {'
    n3 = ('    // TEMP ORACLE（optpipe R56/R57/R58 验证用；验证后还原、不提交）：-O0 也走 optimize_ir。' + NL +
          '    const char* opt_oracle_env = std::getenv("PYADAMAS_OPT_ORACLE");' + NL +
          '    // R58：PYADAMAS_OPT_ORACLE_D（fold/链 oracle）也要能从 -O0 进入 optimize_ir。' + NL +
          '    const char* opt_oracle_d = std::getenv("PYADAMAS_OPT_ORACLE_D");' + NL +
          '    const bool opt_force = (opt_oracle_env != nullptr && opt_oracle_env[0] != ' + Q + '0' + Q + ') ||' + NL +
          '                           opt_oracle_d != nullptr;' + NL +
          '    if (res.errors.empty() && (options.opt_level >= 2 || opt_force)) {')
    o4 = '        optimize_ir(res.mod, options.opt_level, options.loop_opt, options.inline_opt);'
    n4 = ('        optimize_ir(res.mod, options.opt_level >= 2 ? options.opt_level : 2,' + NL +
          '                    options.loop_opt, options.inline_opt);')
    # fold / chain oracle: second env hook after fold_stats() (PYADAMAS_OPT_ORACLE_D/PIPE).
    hook2 = [
        '    // TEMP ORACLE part2（R58 fold/self_unroll 验证用；验证后还原、不提交）：',
        '    //   PYADAMAS_OPT_ORACLE_D=1 -> fold 后返回；PYADAMAS_OPT_ORACLE_PIPE=n/s -> 折后跑链返回。',
        '    {',
        '        const char* opt_oracle_d = std::getenv("PYADAMAS_OPT_ORACLE_D");',
        '        if (opt_oracle_d != nullptr && opt_oracle_d[0] == ' + Q + '1' + Q + ') return;',
        '        const char* op2 = std::getenv("PYADAMAS_OPT_ORACLE_PIPE");',
        '        if (op2 != nullptr && op2[0] != ' + Q + '0' + Q + ') {',
        '            const std::string m2(op2);',
        '            if (m2.find(' + Q + 'n' + Q + ') != std::string::npos) {',
        '                auto gf2 = collect_static_func_globals(m);',
        '                auto rc2 = recursive_functions(m, gf2);',
        '                for (size_t i = 0; i < m.funcs.size(); ++i)',
        '                    inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gf2, rc2,',
        '                                             false);',
        '                for (auto& fptr : m.funcs) rewrite_direct_calls(m, *fptr, gf2);',
        '                for (size_t i = 0; i < m.funcs.size(); ++i)',
        '                    inline_calls_in_function(m, *m.funcs[i], static_cast<int>(i), gf2, rc2,',
        '                                             false);',
        '            }',
        '            if (m2.find(' + Q + 's' + Q + ') != std::string::npos) {',
        '                const int layers2 = self_unroll_layers();',
        '                for (size_t i = 0; i < m.funcs.size(); ++i) {',
        '                    if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), 1)) continue;',
        '                    for (int layer = 2; layer <= layers2; ++layer)',
        '                        if (!self_unroll_function(m, *m.funcs[i], static_cast<int>(i), layer))',
        '                            break;',
        '                }',
        '            }',
        '            return;',
        '        }',
        '    }',
        '',
        '',
    ]
    return [
        ('src/opt/opt.cpp', '#include "opt/stats.h"' + NL + '#include <cstdlib>' + NL,
         '#include "opt/stats.h"' + NL + '#include <cstdlib>' + NL + '#include <string>' + NL),
        ('src/opt/opt.cpp', old2, NL.join(tmpl)),
        ('src/opt/opt.cpp',
         '    fold_stats();' + NL + NL + '    // 再内联静态小函数，然后把剩余静态调用改成直接调用。',
         '    fold_stats();' + NL + NL + '    // 再内联静态小函数，然后把剩余静态调用改成直接调用。' + NL + NL.join(hook2)),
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
                       capture_output=True, timeout=1800)
    if q.returncode != 0:
        say('[oracle] build FAILED')
        say(q.stderr.decode('utf-8', 'replace')[-1200:])
        return None
    exe = os.path.join(bdir, 'pyadamas')
    # Move the oracle binary out of the temp worktree (ir mode does not need rt.o), then
    # remove the worktree to avoid leaving a worktree registration in the main repo.
    keep = os.path.join(work, 'oracle_pyadamas')
    shutil.copy2(exe, keep)
    subprocess.run(['git', '-C', ROOT, 'worktree', 'remove', '--force', repo],
                   capture_output=True)
    say('[oracle] OK: ' + keep + '（临时 worktree 已删除）')
    return keep


# Single case: [2] zero regression + [3] pa output + [4] oracle + [5] A/B + [7] parity.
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
    # pa default path (zero regression)
    q = run([pa, src, os.path.join(d, 'def.s'), '--mode=canonical'])
    if q.returncode != 0:
        r['pa_def_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
        return r
    r['def_ir'] = read_raw(os.path.join(d, 'def.s.ir'))
    r['def_asm'] = read_raw(os.path.join(d, 'def.s'))
    # pa two-pass shape + report
    q = run([pa, src, os.path.join(d, 'ifc.s'), '--mode=canonical', '--opt=ifconv', '--opt-report'])
    if q.returncode == 0:
        r['ifc_ir'] = read_raw(os.path.join(d, 'ifc.s.ir'))
        r['ifc_asm'] = read_raw(os.path.join(d, 'ifc.s'))
        r['ifc_rep'] = q.stderr.decode('utf-8', 'replace')
    else:
        r['pa_opt_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    q = run([pa, src, os.path.join(d, 'li.s'), '--mode=canonical', '--opt=licm,ifconv'])
    if q.returncode == 0:
        r['li_ir'] = read_raw(os.path.join(d, 'li.s.ir'))
        r['li_asm'] = read_raw(os.path.join(d, 'li.s'))
    # single-pass slot forwarding / global forwarding shape (forward_slot_loads / forward_global_loads)
    q = run([pa, src, os.path.join(d, 'fw.s'), '--mode=canonical',
             '--opt=forward_slot_loads', '--opt-report'])
    if q.returncode == 0:
        r['fw_ir'] = read_raw(os.path.join(d, 'fw.s.ir'))
        r['fw_rep'] = q.stderr.decode('utf-8', 'replace')
    else:
        r['fw_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    q = run([pa, src, os.path.join(d, 'fg.s'), '--mode=canonical',
             '--opt=forward_global_loads', '--opt-report'])
    if q.returncode == 0:
        r['fg_ir'] = read_raw(os.path.join(d, 'fg.s.ir'))
        r['fg_rep'] = q.stderr.decode('utf-8', 'replace')
    # fold shape (reference fold_all full sub-transform set) and fold->inline->self_unroll controlled chain
    q = run([pa, src, os.path.join(d, 'fold.s'), '--mode=canonical', '--opt=fold',
             '--opt-report'])
    if q.returncode == 0:
        r['fold_ir'] = read_raw(os.path.join(d, 'fold.s.ir'))
        r['fold_rep'] = q.stderr.decode('utf-8', 'replace')
    else:
        r['fold_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    q = run([pa, src, os.path.join(d, 'sup.s'), '--mode=canonical',
             '--opt=fold,inline,self_unroll', '--opt-report'])
    if q.returncode == 0:
        r['sup_ir'] = read_raw(os.path.join(d, 'sup.s.ir'))
        r['sup_rep'] = q.stderr.decode('utf-8', 'replace')
    else:
        r['sup_fail'] = q.stderr.decode('utf-8', 'replace')[:120]
    # oracle diff IR (t clipping + l/i/f/g single-pass combos; all via PYADAMAS_OPT_ORACLE)
    if oracle:
        for tag, mode in [('i', 'i'), ('ti', 'ti'), ('li', 'li'), ('tli', 'tli'),
                          ('f', 'f'), ('g', 'g')]:
            e = {'PYADAMAS_OPT_ORACLE': mode}
            o = run([oracle, 'ir', '-O0', src], env_extra=e)
            if o.returncode == 0:
                r['or_' + tag] = o.stdout
        # d = return after fold (-O0 entry opened by ORACLE_D in lower.cpp); ns = fold->inline->self_unroll
        e = {'PYADAMAS_OPT_ORACLE': '0', 'PYADAMAS_OPT_ORACLE_D': '1'}
        o = run([oracle, 'ir', '-O0', src], env_extra=e)
        if o.returncode == 0:
            r['or_d'] = o.stdout
        e = {'PYADAMAS_OPT_ORACLE': '0', 'PYADAMAS_OPT_ORACLE_D': '0',
             'PYADAMAS_OPT_ORACLE_PIPE': 'ns'}
        o = run([oracle, 'ir', '-O0', src], env_extra=e)
        if o.returncode == 0:
            r['or_ns'] = o.stdout
    # Parity progress: pa --opt=pipe vs reference ir -O2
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
    # A/B: only rewritten cases need link+run (base always runs)
    if do_run and 'base_ir' in r and 'def_ir' in r:
        need = []
        if r.get('ifc_ir', r['base_ir']) != r['base_ir']:
            need.append(('base', os.path.join(d, 'def.s')))
        if 'ifc_ir' in r and r['ifc_ir'] != r['base_ir']:
            need.append(('ifc', os.path.join(d, 'ifc.s')))
        if 'li_ir' in r and r['li_ir'] != r['base_ir']:
            need.append(('li', os.path.join(d, 'li.s')))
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


def main():
    ap = argparse.ArgumentParser(description='R56 T-OPT：pa -O2 管线框架 + ifconv 一键验证')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0', ''))
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'))
    ap.add_argument('--work', default='')
    ap.add_argument('--jobs', type=int, default=10)
    ap.add_argument('--oracle', default='', help='已构建的 C++ ifconv oracle 编译器路径')
    ap.add_argument('--build-oracle', action='store_true',
                    help='临时 worktree + 内联补丁构建 C++ ifconv oracle（验证后删除）')
    ap.add_argument('--no-run', action='store_true', help='跳过 as+cc+运行 A/B')
    ap.add_argument('--no-m2', action='store_true', help='跳过 M2 进度（pipe vs stage0 -O2）')
    ap.add_argument('--keep', action='store_true', help='保留 work 目录')
    ap.add_argument('--oracle-out', default='',
                    help='R57：把 C++ 单 pass oracle 构建产物复制到该路径后退出（供多 harness 复用）')
    ap.add_argument('--m2-attr', action='store_true',
                    help='R60：M2 逐字节差归因报告（[8]；无 oracle 可跑）')
    ap.add_argument('--m2-attr-json', default='',
                    help='R60：把 [8] 归因逐例结果写 JSON 到该路径')
    a = ap.parse_args()
    stage0 = resolve_stage0(a.stage0)
    if not stage0:
        say('selfhost_optpipe_check: stage0 未找到（--stage0 / build/stage0 / build/lead）')
        return 2
    rt = os.path.join(os.path.dirname(stage0), 'rt.o')
    if not os.path.isfile(rt):
        say('selfhost_optpipe_check: rt.o 不存在：' + rt)
        return 2
    if not os.path.isdir(a.cases):
        say('selfhost_optpipe_check: cases 目录不存在：' + a.cases)
        return 2
    # Reference/oracle stdlib resolution order is PYADAMAS_STDLIB env -> compile-time path -> exe-adjacent dir;
    # the oracle is built in a temp worktree whose compile-time path becomes invalid after removal ->
    # point explicitly at this repo's stdlib (otherwise 41 import/pymod cases fail-closed in oracle ir).
    os.environ.setdefault('PYADAMAS_STDLIB', os.path.join(ROOT, 'stdlib'))
    work = a.work or tempfile.mkdtemp(prefix='selfhost-optpipe-', dir='/tmp')
    os.makedirs(work, exist_ok=True)
    cases = sorted(os.path.join(a.cases, f) for f in os.listdir(a.cases) if f.endswith('.py'))
    say('selfhost_optpipe_check: stage0=%s cases=%d work=%s' % (stage0, len(cases), work))
    pa = build_pa(stage0, work)
    if not pa:
        return 2
    oracle = a.oracle
    if a.build_oracle and not oracle:
        oracle = build_oracle(work, a.jobs)
        if not oracle:
            say('[4] oracle 构建失败')
            return 2
    if oracle and a.oracle_out:
        shutil.copy2(oracle, a.oracle_out)
        say('[oracle] 复制到 %s（--oracle-out）' % a.oracle_out)
        return 0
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
    # [2] zero regression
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
    # pa pass-processable set (unparseable IR ops like setjmp -> fail-closed)
    opt_ok = [r for r in res if 'ifc_ir' in r]
    opt_fail = [r for r in res if 'pa_opt_fail' in r]
    say('[3] pa --opt 可解析 %d/%d（fail-closed %d：%s）'
        % (len(opt_ok), len(res), len(opt_fail),
           ', '.join(r['name'] for r in opt_fail[:6])))
    # [3] dual implementation + idempotence + structure
    dbl_bad = []
    chain_bad = []
    idem_bad = []
    struct_bad = []
    # pa --opt now carries the real per-function vreg_ty size (in-process lower handoff, including
    # ghost vregs), while the plain Python reference still uses the "text max vreg+1" shape; with an
    # oracle the dual implementations compare against the clipped (ti) / unclipped (i) reference
    # shapes, and without one they compare directly (ghost cases counted as note).
    phantom_note = 0
    for r in opt_ok:
        try:
            ref = ns['opt_ifconv_text'](r['base_ir'].decode())
            dbl_target = r.get('or_ti', b'') if oracle else r['ifc_ir']
            if ref.encode() != dbl_target:
                if oracle:
                    dbl_bad.append(r['name'])
                else:
                    phantom_note += 1
            if ns['opt_ifconv_text'](ref) != ref:
                idem_bad.append(r['name'])
            sb = structural_bad(ns, ref)
            if sb:
                struct_bad.append((r['name'], sb))
            cref = ns['opt_ifconv_text'](ns['opt_licm_text'](r['base_ir'].decode()))
            chain_target = r.get('or_tli', b'') if oracle else r.get('li_ir', b'')
            if cref.encode() != chain_target:
                chain_bad.append(r['name'])
        except ValueError as e:
            struct_bad.append((r['name'], str(e)[:80]))
    say('[3] 双实现 ifconv %d/%d；licm,ifconv %d/%d；幂等 %d/%d；结构 0 违规 %d%s'
        % (len(opt_ok) - len(dbl_bad), len(opt_ok), len(opt_ok) - len(chain_bad),
           len(opt_ok), len(opt_ok) - len(idem_bad), len(opt_ok), len(struct_bad),
           ('（无 oracle 时幽灵 vreg 口径差 %d 例，仅参考）' % phantom_note) if phantom_note else ''))
    if dbl_bad or chain_bad or idem_bad or struct_bad:
        ok_all = False
        for n in (dbl_bad[:5] + chain_bad[:5] + idem_bad[:5]):
            say('    FAIL ' + n)
        for n, e in struct_bad[:5]:
            say('    FAIL %s (%s)' % (n, e))
    # [4] oracle diff (single pass / controlled chain byte-for-byte)
    if oracle:
        fw_ok_cases = []
        for tag, key, label in [('i', 'ifc_ir', 'ifconv'),
                                ('li', 'li_ir', 'licm,ifconv'),
                                ('f', 'fw_ir', 'forward_slot_loads'),
                                ('g', 'fg_ir', 'forward_global_loads')]:
            cmp_ok = [r for r in opt_ok if 'or_' + tag in r]
            bad = [r['name'] for r in cmp_ok if r['or_' + tag] != r.get(key, b'')]
            say('[4] oracle %-2s: pa %-22s == C++ %d/%d 逐字节'
                % (tag, label, len(cmp_ok) - len(bad), len(cmp_ok)))
            if bad:
                ok_all = False
                for n in bad[:6]:
                    say('    FAIL ' + n)
            if tag == 'f':
                fw_ok_cases = [r for r in cmp_ok if 'or_f' in r]
        # single-pass gains (forward_slot_loads)
        fw_changed = [r for r in opt_ok if r.get('fw_ir', r['base_ir']) != r['base_ir']]
        fb = sum(r['base_ir'].count(b'\n') for r in fw_changed)
        fa = sum(r['fw_ir'].count(b'\n') for r in fw_changed)
        say('[4] forward_slot_loads changed cases %d/%d；changed 例 IR 行 %d -> %d (%+.2f%%)'
            % (len(fw_changed), len(opt_ok), fb, fa,
               100.0 * (fa - fb) / fb if fb else 0.0))
        fg_changed = [r for r in opt_ok if r.get('fg_ir', r['base_ir']) != r['base_ir']]
        say('    forward_global_loads changed cases %d/%d' % (len(fg_changed), len(opt_ok)))
        # fold shape (reference fold_all full sub-transform set) byte-for-byte + fold,inline,self_unroll controlled chain
        fold_ok = [r for r in opt_ok if 'or_d' in r and 'fold_ir' in r]
        fold_bad = [r['name'] for r in fold_ok if r['or_d'] != r['fold_ir']]
        say('[4] oracle d : pa fold == C++ fold_all %d/%d 逐字节'
            % (len(fold_ok) - len(fold_bad), len(fold_ok)))
        if fold_bad:
            ok_all = False
            for n in fold_bad[:6]:
                say('    FAIL ' + n)
        sup_ok = [r for r in opt_ok if 'or_ns' in r and 'sup_ir' in r]
        ns_known = [r['name'] for r in sup_ok
                    if r['or_ns'] != r['sup_ir'] and r['name'] in KNOWN_NS_DIFF]
        sup_bad = [r['name'] for r in sup_ok
                   if r['or_ns'] != r['sup_ir'] and r['name'] not in KNOWN_NS_DIFF]
        say('[4] oracle ns: pa fold,inline,self_unroll == C++ %d/%d 逐字节'
            '（已知差 %d：inline env_slot 文本不可见 %s）'
            % (len(sup_ok) - len(ns_known) - len(sup_bad), len(sup_ok),
               len(ns_known), ','.join(ns_known)))
        if sup_bad:
            ok_all = False
            for n in sup_bad[:6]:
                say('    FAIL ' + n)
        fold_changed = [r for r in opt_ok if r.get('fold_ir', r['base_ir']) != r['base_ir']]
        say('    fold changed cases %d/%d' % (len(fold_changed), len(opt_ok)))
        su_changed = [r for r in opt_ok
                      if r.get('sup_ir', r['base_ir']) != r.get('fold_ir', r['base_ir'])]
        say('    self_unroll+inline changed cases %d/%d' % (len(su_changed), len(opt_ok)))
    # [5] A/B
    ab_cases = 0
    ab_bad = []
    link_skip = 0
    for r in opt_ok:
        for tag in ['ifc', 'li']:
            if 'ab_' + tag + '_ok' in r:
                ab_cases += 1
                if r['ab_' + tag + '_ok'] == 0:
                    ab_bad.append(r['name'] + '/' + tag)
            elif r.get('ab_' + tag) == 'skip-link':
                link_skip += 1
    say('[5] 语义 A/B：优化产物 stdout+rc == 未优化 %d/%d 一致（链接跳过 %d：'
        'stdlib_pymod extern 模块单独链接不可行，IR 口径已覆盖）'
        % (ab_cases - len(ab_bad), ab_cases, link_skip))
    if ab_bad:
        ok_all = False
        for n in ab_bad[:6]:
            say('    FAIL ' + n)
    # [6] gains
    changed = [r for r in opt_ok if r['ifc_ir'] != r['base_ir']]
    conv = 0
    mer = 0
    import re
    for r in changed:
        m = re.search(r'converted=(\d+)', r.get('ifc_rep', ''))
        conv += int(m.group(1)) if m else 0
        m = re.search(r'merged=(\d+)', r.get('ifc_rep', ''))
        mer += int(m.group(1)) if m else 0
    ib = sum(r['base_ir'].count(b'\n') for r in changed)
    ia = sum(r['ifc_ir'].count(b'\n') for r in changed)
    say('[6] 形态：changed cases %d/%d，converted=%d，merged=%d；changed 例 IR 行 %d -> %d (%+.2f%%)'
        % (len(changed), len(opt_ok), conv, mer, ib, ia,
           100.0 * (ia - ib) / ib if ib else 0.0))
    chain_changed = [r for r in opt_ok if r.get('li_ir', r['base_ir']) != r['base_ir']]
    say('    licm,ifconv changed cases %d/%d' % (len(chain_changed), len(opt_ok)))
    # [7] parity progress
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
        # --opt-strict: must fail-closed while parity is incomplete (default-on gaps remain);
        # once all default-on slots are implemented (gap empty), strict should return rc=0.
        q = run([pa, cases[0], os.path.join(work, 'strict.s'), '--mode=canonical',
                 '--opt-level=2', '--opt-strict'])
        if gap:
            strict_ok = (q.returncode == 2 and '缺 C++ 槽'.encode() in q.stderr)
            strict_disp = 'fail-closed'
        else:
            strict_ok = (q.returncode == 0)
            strict_disp = '无默认开缺口 -> rc=0'
        say('    --opt-level=2 --opt-strict: %s（rc=%d）'
            % ('OK' if strict_ok else 'FAIL', q.returncode))
        if not strict_ok:
            ok_all = False
    # [8] parity diff attribution (--m2-attr)
    if a.m2_attr:
        attr = []
        for r in sorted(res, key=lambda x: x['name']):
            if 'pipe_ir' not in r and 'pipe_fail' not in r:
                continue
            cls, detail = m2_attr_classify(r['name'], r.get('pipe_ir'),
                                           r.get('st0_o2'), r.get('pipe_fail', ''))
            attr.append({'name': r['name'], 'class': cls, 'detail': detail})
        counts = {}
        for it in attr:
            counts[it['class']] = counts.get(it['class'], 0) + 1
        say('[8] M2 差归因（%d 例；stage0 ir -O2 vs pa --opt=pipe；口径见 docs/arch/133）'
            % len(attr))
        for cls in sorted(counts):
            say('    %-16s %d' % (cls, counts[cls]))
        for it in attr:
            if it['class'] != 'EQUAL':
                say('    %-24s %-16s %s' % (it['name'], it['class'], it['detail']))
        if a.m2_attr_json:
            import json as _json
            with open(a.m2_attr_json, 'w') as fj:
                _json.dump(attr, fj, indent=1, ensure_ascii=False)
            say('    JSON: ' + a.m2_attr_json)
    say('')
    say('selfhost_optpipe_check: %s' % ('PASS' if ok_all else 'FAIL'))
    if not a.keep and not a.work:
        shutil.rmtree(work, ignore_errors=True)
    return 0 if ok_all else 1


if __name__ == '__main__':
    sys.exit(main())
