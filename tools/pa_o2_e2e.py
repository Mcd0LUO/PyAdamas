#!/usr/bin/env python3
"""tools/pa_o2_e2e.py —— pa --opt-level=2 端到端产物/性能验证（R60 T-PERF-O2）。

背景：M2 的 85.7% 口径只有 IR 文本逐字节（pa --opt=pipe 的 .ir == stage0 ir -O2），
不等于「拿得到优化 asm / 优化二进制」。本工具验证端到端：

  corpus  对 canonical 语料（tests/compiler/asm_cases）逐例跑
          pa <src> <out.s> --mode=canonical [-O0 | --opt-level=2]：
          * 是否真的产出 asm（fail-closed 归因：IR 模型/asm rt 表/lower 覆盖）；
          * -O0 与 -O2 的 IR/asm 是否与 stage0 参考逐字节（contract env）；
          * 可选 --prod-env-ref：-O2 IR 对拍 stage0 生产默认 env（非简化开关）；
  bench   对 bench/compare 12 基准：
          * pa canonical 可编译子集（-O0 / -O2）编译+as+cc+rt.o 链接+运行正确性；
          * stage0 -O0/-O2（build）与 g++ -O2（.cpp）对照；
          * pin-min 墙钟（复用 bench/pinbench.py）与 callgrind Ir；
          * pa -O2 的 IR/asm 与 stage0 -O2 逐字节（contract env）；
          * 可选 --hybrid：stage0 -O2 + pa-class backend env（contract env + VECT=0），
            用来把「pa 后端-优化档差距」拆成「C++ 后端优化开关」与「pa asm 发射质量」两块。

只读使用 stage0 与仓库源；所有产物写 --work（默认 /tmp/pa-o2-e2e）。不改 C++/runtime/selfhost。

用法：
  python3 tools/pa_o2_e2e.py corpus [--stage0 PATH] [--work DIR] [--jobs 12] [--prod-env-ref]
  python3 tools/pa_o2_e2e.py bench  [--rounds 15] [--no-callgrind] [--hybrid] [--pin-cpu auto]
  python3 tools/pa_o2_e2e.py all    [--corpus/--bench 的全部参数]
  公共：--stage0 --work --json --md --keep --jobs
退出码：0 = 测量完成（FAIL 明细在报告/JSON 里）；2 = 环境/构建错误。
结论与数据见 docs/arch/135-r60-pa-o2-e2e.md。
"""

import argparse
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# canonical -O0 契约的简化开关（与 tools/selfhost_optpipe_check.py 的 SIMPLIFY_ENV 同集；
# M2 的 IR 对拍即在此 env 下做）。注意：这是 -O0 契约 env，不是生产 -O2 默认 env。
CONTRACT_ENV = {
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0', 'PYADAMAS_TYPE_TAGS': '0',
}
BENCH_SKIP = ('run_compare.py',)
VARIANT_LABEL = {
    'pa0': 'pa -O0', 'pa2': 'pa -O2', 's0': 'stage0 -O0',
    's2': 'stage0 -O2', 'cpp': 'C++ -O2', 'hyb': 'stage0 -O2+pa级后端',
}


def say(msg=''):
    sys.stdout.write(str(msg) + chr(10))
    sys.stdout.flush()


def clean_env():
    env = dict(os.environ)
    for k in list(env):
        if k.startswith('PYADAMAS_'):
            del env[k]
    env['PYADAMAS_STDLIB'] = os.path.join(ROOT, 'stdlib')
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；M2 的 IR 对拍显式开契约模式。
    env['CANON_IR_TEXT'] = '1'
    return env


def contract_env():
    env = clean_env()
    env.update(CONTRACT_ENV)
    return env


def run(cmd, env=None, timeout=900):
    try:
        return subprocess.run(cmd, capture_output=True, env=env or clean_env(),
                              cwd=ROOT, timeout=timeout)
    except (OSError, subprocess.SubprocessError) as e:
        return subprocess.CompletedProcess(cmd, 124, b'', str(e).encode())


def first_line(data):
    text = data.decode('utf-8', 'replace') if isinstance(data, bytes) else str(data)
    for ln in text.splitlines():
        if ln.strip():
            return ln.strip()
    return ''


def file_meta(path):
    h = hashlib.sha256()
    n = 0
    with open(path, 'rb') as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
            n += len(b)
    return {'path': path, 'bytes': n, 'sha256': h.hexdigest()[:16]}


def timestr():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def resolve_stage0(arg):
    cand = [arg if arg else os.environ.get('PYADAMAS_STAGE0', ''),
            os.path.join(ROOT, 'build', 'stage0', 'pyadamas'),
            os.path.join(ROOT, 'build', 'lead', 'pyadamas')]
    for c in cand:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return ''


def build_pa(stage0, work):
    bin_dir = os.path.join(work, 'bin')
    os.makedirs(bin_dir, exist_ok=True)
    src = os.path.join(work, 'pa_compiler_src.py')
    mf = os.path.join(ROOT, 'tools', 'selfhost_manifest.py')
    p = subprocess.run([sys.executable, mf, '--emit', 'compiler'],
                       capture_output=True, cwd=ROOT, timeout=300)
    if p.returncode != 0:
        say('[build] selfhost_manifest --emit compiler 失败')
        say(first_line(p.stderr))
        return ''
    with open(src, 'wb') as f:
        f.write(p.stdout)
    exe = os.path.join(bin_dir, 'pa')
    q = run([stage0, 'build', '-O1', '-o', exe, src], timeout=900)
    if q.returncode != 0:
        say('[build] pa_compiler 构建失败 rc=' + str(q.returncode))
        say(first_line(q.stderr))
        return ''
    say('[build] pa = %s（manifest --emit compiler，stage0=%s）' % (exe, stage0))
    return exe


def write_json(path, payload):
    if not path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(payload, f, ensure_ascii=False, indent=1)
        f.write(chr(10))


def write_text(path, text):
    if not path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        f.write(text)


def fmt_ratio(a, b):
    if not a or not b:
        return '-'
    return '%.2f' % (a / b)


def ratio_list(a, b):
    if not a or not b:
        return None
    return a / b


def median(vals):
    vals = sorted(v for v in vals if v is not None)
    if not vals:
        return None
    n = len(vals)
    if n % 2:
        return vals[n // 2]
    return (vals[n // 2 - 1] + vals[n // 2]) / 2.0


def md_table(headers, rows):
    out = ['| ' + ' | '.join(headers) + ' |',
           '|' + '|'.join(['---'] * len(headers)) + '|']
    for r in rows:
        out.append('| ' + ' | '.join(str(c) for c in r) + ' |')
    return chr(10).join(out)


# ────────────────────────────── corpus ──────────────────────────────

FAIL_KIND = (
    ('unknown IR op', 'ir_model'),
    ('ir_model:', 'ir_model'),
    ('asm.py: error', 'asm_rt'),
    ('unsupported:', 'lower'),
)


def classify_fail(stderr):
    msg = first_line(stderr)
    for pat, kind in FAIL_KIND:
        if pat in msg:
            return kind, msg
    return ('other', msg) if msg else ('other', 'rc!=0')


def corpus_one(stage0, pa, case, outdir, prod_env_ref):
    stem = os.path.basename(case)[:-3]
    o0 = os.path.join(outdir, stem + '.o0.s')
    o2 = os.path.join(outdir, stem + '.o2.s')
    for stale in (o0, o0 + '.ir', o2, o2 + '.ir'):
        if os.path.exists(stale):
            os.remove(stale)
    r0 = run([pa, case, o0, '--mode=canonical'])
    r2 = run([pa, case, o2, '--mode=canonical', '--opt-level=2'])
    d = {'case': os.path.basename(case), 'o0_rc': r0.returncode, 'o2_rc': r2.returncode}
    if r0.returncode != 0:
        d['o0_fail'] = first_line(r0.stderr)
    if r2.returncode != 0:
        kind, msg = classify_fail(r2.stderr)
        d['o2_fail_kind'] = kind
        d['o2_fail'] = msg
    env = contract_env()
    if r0.returncode == 0:
        ref_ir0 = run([stage0, 'ir', '-O0', case], env=env)
        ref_asm0 = run([stage0, 'asm', '-O0', case], env=env)
        pa_ir0 = open(o0 + '.ir', 'rb').read()
        pa_asm0 = open(o0, 'rb').read()
        d['o0_ir_eq'] = (ref_ir0.returncode == 0 and pa_ir0 == ref_ir0.stdout)
        d['o0_asm_eq'] = (ref_asm0.returncode == 0 and pa_asm0 == ref_asm0.stdout)
        d['o0_asm_lines'] = pa_asm0.count(b'\n')
    if r2.returncode == 0:
        ref_ir2 = run([stage0, 'ir', '-O2', case], env=env)
        ref_asm2 = run([stage0, 'asm', '-O2', case], env=env)
        pa_ir2 = open(o2 + '.ir', 'rb').read()
        pa_asm2 = open(o2, 'rb').read()
        d['o2_ir_eq'] = (ref_ir2.returncode == 0 and pa_ir2 == ref_ir2.stdout)
        d['o2_asm_eq'] = (ref_asm2.returncode == 0 and pa_asm2 == ref_asm2.stdout)
        d['o2_asm_lines'] = pa_asm2.count(b'\n')
        d['st0_o2_asm_lines'] = ref_asm2.stdout.count(b'\n')
        if prod_env_ref:
            ref_prod = run([stage0, 'ir', '-O2', case], env=clean_env())
            d['o2_ir_eq_prod_env'] = (ref_prod.returncode == 0 and pa_ir2 == ref_prod.stdout)
    return d


def cmd_corpus(args, stage0, pa, work):
    if args.mode == 'all':
        json_path = os.path.join(work, 'results', 'corpus.json')
        md_path = os.path.join(work, 'results', 'corpus.md')
    else:
        json_path, md_path = args.json, args.md
    cases_dir = os.path.abspath(args.cases)
    if not os.path.isdir(cases_dir):
        say('corpus: cases 目录不存在：' + cases_dir)
        return 2
    outdir = os.path.join(work, 'corpus')
    os.makedirs(outdir, exist_ok=True)
    cases = sorted(os.path.join(cases_dir, f) for f in os.listdir(cases_dir)
                   if f.endswith('.py'))
    say('== canonical 语料端到端：%d 例（pa -O0 / --opt-level=2）==' % len(cases))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        rows = list(ex.map(lambda c: corpus_one(
            stage0, pa, c, outdir, args.prod_env_ref), cases))
    n = len(rows)
    o0_ok = [r for r in rows if r['o0_rc'] == 0]
    o2_ok = [r for r in rows if r['o2_rc'] == 0]
    o2_fail = [r for r in rows if r['o2_rc'] != 0]
    ir0 = sum(1 for r in o0_ok if r.get('o0_ir_eq'))
    asm0 = sum(1 for r in o0_ok if r.get('o0_asm_eq'))
    ir2 = sum(1 for r in o2_ok if r.get('o2_ir_eq'))
    asm2 = sum(1 for r in o2_ok if r.get('o2_asm_eq'))
    prod_eq = (sum(1 for r in o2_ok if r.get('o2_ir_eq_prod_env'))
               if args.prod_env_ref else None)
    kinds = {}
    for r in o2_fail:
        k = r.get('o2_fail_kind', 'other')
        kinds[k] = kinds.get(k, 0) + 1
    rows_md = [
        ('pa -O0 产出 asm', '%d/%d' % (len(o0_ok), n), 'canonical -O0 端到端'),
        ('pa --opt-level=2 产出 asm',
         '%d/%d（%.1f%%）' % (len(o2_ok), n, 100.0 * len(o2_ok) / n),
         'canonical -O2 端到端'),
        ('-O2 fail-closed 归因',
         '、'.join('%s=%d' % (k, v) for k, v in sorted(kinds.items())) or '-',
         'IR 模型 / asm rt 表 / lower 覆盖'),
        ('-O0 IR 逐字节', '%d/%d' % (ir0, len(o0_ok)), 'vs stage0 ir -O0（contract env）'),
        ('-O0 asm 逐字节', '%d/%d' % (asm0, len(o0_ok)), 'vs stage0 asm -O0（contract env）'),
        ('M2 IR 逐字节（-O2）',
         '%d/%d（%.1f%%）' % (ir2, len(o2_ok), 100.0 * ir2 / len(o2_ok)),
         'vs stage0 ir -O2（contract env；M2 口径）'),
        ('-O2 asm 逐字节',
         '%d/%d（%.1f%%）' % (asm2, len(o2_ok), 100.0 * asm2 / len(o2_ok)),
         'vs stage0 asm -O2（contract env）'),
    ]
    if prod_eq is not None:
        rows_md.append(('-O2 IR 逐字节（生产默认 env）', '%d/%d' % (prod_eq, len(o2_ok)),
                        'vs stage0 ir -O2（生产 env；非简化开关）'))
    lines = [md_table(['指标', '数值', '口径'], rows_md)]
    if o2_fail:
        lines.append('')
        lines.append('### -O2 fail-closed 明细（%d 例）' % len(o2_fail))
        lines.append('')
        lines.append(md_table(['用例', '类别', '首行'],
                              [(r['case'], r.get('o2_fail_kind', 'other'),
                                r.get('o2_fail', '')) for r in o2_fail]))
    md = '## canonical 语料端到端（%d 例）' % n + chr(10) + chr(10) + chr(10).join(lines) + chr(10)
    say(chr(10) + md)
    doc = {'schema': 'r60-pa-o2-e2e/corpus/1', 'generated_at': timestr(),
           'root': ROOT, 'stage0': file_meta(stage0), 'pa': file_meta(pa),
           'cases': os.path.relpath(cases_dir, ROOT),
           'contract_env': CONTRACT_ENV,
           'summary': {'cases': n, 'o0_ok': len(o0_ok), 'o2_ok': len(o2_ok),
                       'o2_fail_kinds': kinds, 'o0_ir_eq': ir0, 'o0_asm_eq': asm0,
                       'm2_ir_eq': ir2, 'm2_asm_eq': asm2,
                       'prod_env_ir_eq': prod_eq},
           'rows': rows}
    write_json(json_path, doc)
    write_text(md_path, md)
    return 0


# ────────────────────────────── bench ──────────────────────────────

def asm_to_bin(asm_path, out_path, rt_o):
    obj = out_path + '.o'
    a = run(['as', '--64', '-o', obj, asm_path])
    if a.returncode != 0:
        return False, 'as: ' + first_line(a.stderr)
    c = run(['cc', '-O0', '-o', out_path, obj, rt_o, '-lm', '-lpthread', '-ldl'])
    if c.returncode != 0:
        return False, 'cc: ' + first_line(c.stderr)
    return True, ''


def compile_pa(pa, src, asm_path, o2):
    argv = [pa, src, asm_path, '--mode=canonical']
    if o2:
        argv.append('--opt-level=2')
    t0 = time.perf_counter()
    p = run(argv)
    ms = (time.perf_counter() - t0) * 1000.0
    return p.returncode, ms, p.stderr


def compile_stage0(stage0, src, out, level, env):
    t0 = time.perf_counter()
    p = run([stage0, 'build', level, '-o', out, src], env=env)
    ms = (time.perf_counter() - t0) * 1000.0
    return p.returncode, ms, p.stderr


def bench_build_one(args, stage0, pa, name, outdir, rt_o, hyb_env):
    py = os.path.join(os.path.abspath(args.bench), name + '.py')
    cpp = os.path.join(os.path.abspath(args.bench), name + '.cpp')
    d = {'name': name, 'variants': {}, 'errors': {}}
    entry = d['variants']
    # pa -O0
    asm0 = os.path.join(outdir, name + '.pa0.s')
    rc, ms, err = compile_pa(pa, py, asm0, False)
    if rc == 0:
        ok, lerr = asm_to_bin(asm0, os.path.join(args.work, 'bin', name + '.pa0'), rt_o)
        if ok:
            entry['pa0'] = {'bin': os.path.join(args.work, 'bin', name + '.pa0'),
                            'compile_ms': ms, 'asm': asm0}
        else:
            d['errors']['pa0'] = lerr
    else:
        d['errors']['pa0'] = first_line(err) or 'rc=%d' % rc
    # pa -O2
    asm2 = os.path.join(outdir, name + '.pa2.s')
    rc, ms, err = compile_pa(pa, py, asm2, True)
    if rc == 0:
        ok, lerr = asm_to_bin(asm2, os.path.join(args.work, 'bin', name + '.pa2'), rt_o)
        if ok:
            entry['pa2'] = {'bin': os.path.join(args.work, 'bin', name + '.pa2'),
                            'compile_ms': ms, 'asm': asm2,
                            'ir_path': asm2 + '.ir'}
        else:
            d['errors']['pa2'] = lerr
    else:
        kind, msg = classify_fail(err)
        d['errors']['pa2'] = msg
        d['errors']['pa2_kind'] = kind
    # stage0 -O0 / -O2（生产默认 env）
    prod = clean_env()
    for tag, level in (('s0', '-O0'), ('s2', '-O2')):
        out = os.path.join(args.work, 'bin', name + '.' + tag)
        rc, ms, err = compile_stage0(stage0, py, out, level, prod)
        if rc == 0:
            entry[tag] = {'bin': out, 'compile_ms': ms}
        else:
            d['errors'][tag] = first_line(err) or 'rc=%d' % rc
    # C++ -O2
    gxx = shutil.which('g++')
    if gxx and os.path.isfile(cpp):
        out = os.path.join(args.work, 'bin', name + '.cpp')
        t0 = time.perf_counter()
        p = subprocess.run([gxx, '-O2', '-o', out, cpp], capture_output=True, timeout=300)
        ms = (time.perf_counter() - t0) * 1000.0
        if p.returncode == 0:
            entry['cpp'] = {'bin': out, 'compile_ms': ms}
        else:
            d['errors']['cpp'] = first_line(p.stderr) or 'rc=%d' % p.returncode
    # 可选 hybrid：stage0 -O2 + pa 级后端 env
    if args.hybrid:
        out = os.path.join(args.work, 'bin', name + '.hyb')
        rc, ms, err = compile_stage0(stage0, py, out, '-O2', hyb_env)
        if rc == 0:
            entry['hyb'] = {'bin': out, 'compile_ms': ms}
        else:
            d['errors']['hyb'] = first_line(err) or 'rc=%d' % rc
    # 产物 parity（contract env；只有 pa2 成功时才有 .ir/.s）
    d['parity'] = {}
    if 'pa2' in entry:
        env = contract_env()
        py_abs = os.path.abspath(py)
        ref_ir = run([stage0, 'ir', '-O2', py_abs], env=env)
        ref_asm = run([stage0, 'asm', '-O2', py_abs], env=env)
        pa_ir = open(entry['pa2']['ir_path'], 'rb').read()
        pa_asm = open(entry['pa2']['asm'], 'rb').read()
        d['parity']['o2_ir_eq'] = (ref_ir.returncode == 0 and pa_ir == ref_ir.stdout)
        d['parity']['o2_asm_eq'] = (ref_asm.returncode == 0 and pa_asm == ref_asm.stdout)
        d['parity']['o2_asm_lines'] = pa_asm.count(b'\n')
        d['parity']['st0_o2_asm_lines'] = ref_asm.stdout.count(b'\n')
        if args.hybrid:
            d['parity']['hyb_ir_eq'] = d['parity']['o2_ir_eq']
    return d


def callgrind_ir(exe, cgdir, tag):
    if not shutil.which('valgrind'):
        return None
    out = os.path.join(cgdir, tag + '.cg')
    os.makedirs(cgdir, exist_ok=True)
    try:
        p = subprocess.run(['valgrind', '--tool=callgrind',
                            '--callgrind-out-file=' + out, exe],
                           capture_output=True, timeout=1800)
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r'Collected\s*:\s*(\d+)', p.stderr.decode('utf-8', 'replace'))
    if p.returncode != 0 or not m:
        return None
    return int(m.group(1))


def cmd_bench(args, stage0, pa, work):
    if args.mode == 'all':
        json_path = os.path.join(work, 'results', 'bench.json')
        md_path = os.path.join(work, 'results', 'bench.md')
    else:
        json_path, md_path = args.json, args.md
    sys.path.insert(0, os.path.join(ROOT, 'bench'))
    import pinbench  # noqa: E402
    bench_dir = os.path.abspath(args.bench)
    names = sorted(os.path.basename(p)[:-3] for p in glob.glob(os.path.join(bench_dir, '*.py'))
                   if os.path.basename(p) not in BENCH_SKIP)
    outdir = os.path.join(work, 'bench')
    os.makedirs(outdir, exist_ok=True)
    os.makedirs(os.path.join(work, 'bin'), exist_ok=True)
    rt_o = os.path.join(os.path.dirname(stage0), 'rt.o')
    if not os.path.isfile(rt_o):
        say('bench: rt.o 不存在：' + rt_o)
        return 2
    hyb_env = contract_env()
    hyb_env['PYADAMAS_VECT'] = '0'
    say('== bench/compare：%d 个基准（pa canonical 可编译子集 + stage0/C++ 对照）==' % len(names))
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        rows = list(ex.map(lambda n: bench_build_one(
            args, stage0, pa, n, outdir, rt_o, hyb_env), names))
    by = {r['name']: r for r in rows}
    # 墙钟 + 输出正确性（pin-min）
    cpu = pinbench.pick_cpu(args.pin_cpu)
    say('[measure] pin-min cpu=%s rounds=%d load=%s' % (cpu, args.rounds,
                                                       pinbench.loadavg()))
    for r in rows:
        variants = [v for v in ('pa0', 'pa2', 's0', 's2', 'cpp', 'hyb') if v in r['variants']]
        langs = {v: [r['variants'][v]['bin']] for v in variants}
        if len(langs) < 2:
            continue
        try:
            m = pinbench.measure_case(r['name'], langs, cpu, rounds=args.rounds)
        except Exception as e:  # noqa: BLE001 —— 测量失败记录不中断
            r['measure_error'] = str(e)
            continue
        r['wall_s'] = {v: m['stats'][v]['min'] for v in langs}
        r['wall_median_s'] = {v: m['stats'][v]['median'] for v in langs}
        r['wall_noise'] = {v: (m['stats'][v]['median'] / m['stats'][v]['min']
                               if m['stats'][v]['min'] else None) for v in langs}
        r['output_same'] = m['output_same']
        ref = r['wall_s'].get('s2')
        r['output_ref_ok'] = all(
            m['outputs'][v] == m['outputs']['s2']
            for v in langs if 's2' in m['outputs'])
        if ref:
            r['wall_ratio_pa2_pa0'] = (r['wall_s']['pa2'] / r['wall_s']['pa0']
                                       if ('pa2' in r['wall_s'] and 'pa0' in r['wall_s'])
                                       else None)
            r['wall_ratio_pa2_s2'] = (r['wall_s'].get('pa2', 0) / ref) or None
    # callgrind Ir（并行）
    if not args.no_callgrind:
        cgdir = os.path.join(work, 'cg')
        say('[ir] callgrind 动态 Ir ...')
        tasks = []
        for r in rows:
            for v in ('pa0', 'pa2', 's0', 's2', 'cpp', 'hyb'):
                if v in r['variants']:
                    tasks.append((r, v))
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
            futs = {ex.submit(callgrind_ir, r['variants'][v]['bin'], cgdir,
                              r['name'] + '.' + v): (r, v) for r, v in tasks}
            for fut in concurrent.futures.as_completed(futs):
                r, v = futs[fut]
                try:
                    val = fut.result()
                except Exception:  # noqa: BLE001
                    val = None
                if val is not None:
                    r['variants'][v]['ir'] = val
        for r in rows:
            if r['variants'].get('pa2', {}).get('ir') and r['variants'].get('s2', {}).get('ir'):
                r['ir_ratio_pa2_s2'] = (r['variants']['pa2']['ir']
                                        / r['variants']['s2']['ir'])
            if r['variants'].get('pa2', {}).get('ir') and r['variants'].get('pa0', {}).get('ir'):
                r['ir_ratio_pa2_pa0'] = (r['variants']['pa2']['ir']
                                         / r['variants']['pa0']['ir'])
    # ── Markdown ──
    vs = ('pa0', 'pa2', 's0', 's2', 'cpp', 'hyb')
    def wall_cell(r, v):
        w = r.get('wall_s', {}).get(v)
        return '-' if w is None else '%.2f' % (w * 1000.0)
    def ir_cell(r, v):
        n = r['variants'].get(v, {}).get('ir')
        return '-' if n is None else '%.1fM' % (n / 1e6)
    wall_rows = []
    for r in rows:
        ws = r.get('wall_s', {})
        wall_rows.append([
            r['name'], wall_cell(r, 'pa0'), wall_cell(r, 'pa2'), wall_cell(r, 's0'),
            wall_cell(r, 's2'), wall_cell(r, 'cpp'), wall_cell(r, 'hyb'),
            fmt_ratio(ws.get('pa0'), ws.get('pa2')),
            fmt_ratio(ws.get('s0'), ws.get('s2')),
            fmt_ratio(ws.get('pa2'), ws.get('cpp'))])
    wall_ratio_pa = [ratio_list(r.get('wall_s', {}).get('pa0'),
                                r.get('wall_s', {}).get('pa2')) for r in rows]
    wall_ratio_s0s2 = [ratio_list(r.get('wall_s', {}).get('s0'),
                                  r.get('wall_s', {}).get('s2')) for r in rows]
    wall_ratio_pa2s2 = [ratio_list(r.get('wall_s', {}).get('pa2'),
                                   r.get('wall_s', {}).get('s2')) for r in rows]
    ir_rows = []
    for r in rows:
        rv = r['variants']
        ir_rows.append([r['name'], ir_cell(r, 'pa0'), ir_cell(r, 'pa2'), ir_cell(r, 's0'),
                        ir_cell(r, 's2'), ir_cell(r, 'cpp'), ir_cell(r, 'hyb'),
                        fmt_ratio(rv.get('pa0', {}).get('ir'), rv.get('pa2', {}).get('ir')),
                        fmt_ratio(rv.get('s0', {}).get('ir'), rv.get('s2', {}).get('ir')),
                        fmt_ratio(rv.get('pa2', {}).get('ir'), rv.get('cpp', {}).get('ir'))])
    ir_ratio_pa = [ratio_list(r['variants'].get('pa0', {}).get('ir'),
                              r['variants'].get('pa2', {}).get('ir')) for r in rows]
    ir_ratio_s0s2 = [ratio_list(r['variants'].get('s0', {}).get('ir'),
                                r['variants'].get('s2', {}).get('ir')) for r in rows]
    ir_ratio_pa2s2 = [ratio_list(r['variants'].get('pa2', {}).get('ir'),
                                 r['variants'].get('s2', {}).get('ir')) for r in rows]
    par_rows = []
    for r in rows:
        p = r.get('parity', {})
        par_rows.append([
            r['name'],
            '是' if p.get('o2_ir_eq') else ('否' if 'o2_ir_eq' in p else '-'),
            '是' if p.get('o2_asm_eq') else ('否' if 'o2_asm_eq' in p else '-'),
            '%.1f' % r['variants']['pa2']['compile_ms'] if 'pa2' in r['variants'] else '-',
            '%.1f' % r['variants']['s2']['compile_ms'] if 's2' in r['variants'] else '-',
            str(p.get('o2_asm_lines', '-')) + '/' + str(p.get('st0_o2_asm_lines', '-'))])
    fail_rows = []
    for r in rows:
        e = r.get('errors', {})
        if e:
            fail_rows.append([r['name'], e.get('pa0', '-'), (e.get('pa2_kind', '') +
                              (' ' if e.get('pa2_kind') else '') + e.get('pa2', '-'))])
    lines = []
    lines.append('### 墙钟（pin-min 最小值，ms）')
    lines.append('')
    lines.append(md_table(['用例', 'pa -O0', 'pa -O2', 'stage0 -O0', 'stage0 -O2',
                           'C++ -O2', 'stage0 -O2+pa级后端', 'pa -O2 提速',
                           'stage0 -O2 提速', 'pa -O2/C++ -O2'], wall_rows))
    lines.append('')
    lines.append('提速 = O0 墙钟 / O2 墙钟（>1 表示 -O2 更快）；末列 = pa -O2 / C++ -O2（>1 表示 pa 更慢）。'
                 '中位数：pa -O2 提速 %s、stage0 -O2 提速 %s、pa -O2/stage0 -O2 %s、pa -O2/C++ -O2 %s。'
                 % (fmt_ratio(median(wall_ratio_pa), 1.0) if median(wall_ratio_pa) else '-',
                    fmt_ratio(median(wall_ratio_s0s2), 1.0) if median(wall_ratio_s0s2) else '-',
                    fmt_ratio(median(wall_ratio_pa2s2), 1.0) if median(wall_ratio_pa2s2) else '-',
                    fmt_ratio(median([ratio_list(r.get('wall_s', {}).get('pa2'),
                                                 r.get('wall_s', {}).get('cpp')) for r in rows]), 1.0)))
    lines.append('')
    lines.append('### 动态指令数（callgrind Ir，百万）')
    lines.append('')
    lines.append(md_table(['用例', 'pa -O0', 'pa -O2', 'stage0 -O0', 'stage0 -O2',
                           'C++ -O2', 'stage0 -O2+pa级后端', 'pa -O2 提速',
                           'stage0 -O2 提速', 'pa -O2/C++ -O2'], ir_rows))
    lines.append('')
    lines.append('中位数：pa -O2 提速 %s、stage0 -O2 提速 %s、pa -O2/stage0 -O2 %s。'
                 % (fmt_ratio(median(ir_ratio_pa), 1.0) if median(ir_ratio_pa) else '-',
                    fmt_ratio(median(ir_ratio_s0s2), 1.0) if median(ir_ratio_s0s2) else '-',
                    fmt_ratio(median(ir_ratio_pa2s2), 1.0) if median(ir_ratio_pa2s2) else '-'))
    lines.append('')
    lines.append('### pa -O2 产物 parity 与编译耗时')
    lines.append('')
    lines.append(md_table(['用例', 'pa2 IR==st0 ir -O2', 'pa2 asm==st0 asm -O2',
                           'pa2 编译 ms', 'stage0 -O2 编译 ms', 'pa2/st0 asm 行'],
                          par_rows))
    if fail_rows:
        lines.append('')
        lines.append('### pa canonical 失败/降级（基准子集）')
        lines.append('')
        lines.append(md_table(['用例', 'pa -O0 失败', 'pa -O2 失败'], fail_rows))
    summary = {
        'bench_total': len(rows),
        'pa_o0_ok': sum(1 for r in rows if 'pa0' in r['variants']),
        'pa_o2_ok': sum(1 for r in rows if 'pa2' in r['variants']),
        'o2_ir_eq': sum(1 for r in rows if r.get('parity', {}).get('o2_ir_eq')),
        'o2_asm_eq': sum(1 for r in rows if r.get('parity', {}).get('o2_asm_eq')),
        'output_same_all': all(r.get('output_same', True) for r in rows),
    }
    md = '## bench/compare 端到端（%d 例）' % len(rows) + chr(10) + chr(10) + \
        chr(10).join(lines) + chr(10)
    say(chr(10) + md)
    doc = {'schema': 'r60-pa-o2-e2e/bench/1', 'generated_at': timestr(),
           'root': ROOT, 'stage0': file_meta(stage0), 'pa': file_meta(pa),
           'bench_dir': os.path.relpath(bench_dir, ROOT),
           'contract_env': CONTRACT_ENV,
           'measure': {'mode': 'pin-min', 'cpu': cpu, 'rounds': args.rounds,
                       'loadavg': pinbench.loadavg()},
           'summary': summary, 'rows': rows}
    write_json(json_path, doc)
    write_text(md_path, md)
    return 0


# ────────────────────────────── main ──────────────────────────────

def main():
    ap = argparse.ArgumentParser(description='pa --opt-level=2 端到端产物/性能验证（R60）')
    ap.add_argument('mode', nargs='?', default='all',
                    choices=['corpus', 'bench', 'all'], help='跑哪块（默认 all）')
    ap.add_argument('--stage0', default=os.environ.get('PYADAMAS_STAGE0', ''),
                    help='stage0 编译器（默认 build/stage0 或 build/lead/pyadamas）')
    ap.add_argument('--work', default='/tmp/pa-o2-e2e', help='产物目录（默认 /tmp/pa-o2-e2e）')
    ap.add_argument('--json', default='', help='JSON 路径（默认 <work>/results/<mode>.json）')
    ap.add_argument('--md', default='', help='Markdown 路径（默认 <work>/results/<mode>.md）')
    ap.add_argument('--jobs', type=int, default=12, help='编译/对拍并行度（默认 12）')
    ap.add_argument('--cases', default=os.path.join(ROOT, 'tests', 'compiler', 'asm_cases'),
                    help='canonical 语料目录')
    ap.add_argument('--bench', default=os.path.join(ROOT, 'bench', 'compare'),
                    help='基准目录（默认 bench/compare）')
    ap.add_argument('--prod-env-ref', action=argparse.BooleanOptionalAction,
                    default=True,
                    help='corpus：额外用生产默认 env 对拍 -O2 IR（默认开）')
    ap.add_argument('--rounds', type=int, default=15, help='pin-min 轮数（默认 15）')
    ap.add_argument('--pin-cpu', default='auto', help='绑核（auto=自动选空闲核）')
    ap.add_argument('--no-callgrind', action='store_true', help='跳过 callgrind Ir')
    ap.add_argument('--hybrid', action='store_true',
                    help='bench：加 stage0 -O2 + pa 级后端 env 对照（分解后端差距）')
    ap.add_argument('--keep', action='store_true', help='保留 work（默认也保留，占位）')
    args = ap.parse_args()
    stage0 = resolve_stage0(args.stage0)
    if not stage0:
        say('pa_o2_e2e: 找不到 stage0（--stage0 / build/stage0 / build/lead）')
        return 2
    work = os.path.abspath(args.work)
    os.makedirs(work, exist_ok=True)
    resdir = os.path.join(work, 'results')
    if not args.json:
        args.json = os.path.join(resdir, args.mode + '.json')
    if not args.md:
        args.md = os.path.join(resdir, args.mode + '.md')
    say('pa_o2_e2e: stage0=%s work=%s' % (stage0, work))
    meta = {'stage0': stage0, 'work': work, 'git': subprocess.run(
        ['git', '-C', ROOT, 'rev-parse', '--short', 'HEAD'],
        capture_output=True, text=True).stdout.strip()}
    pa = build_pa(stage0, work)
    if not pa:
        return 2
    rc = 0
    if args.mode in ('corpus', 'all'):
        rc = cmd_corpus(args, stage0, pa, work) or rc
    if args.mode in ('bench', 'all'):
        rc = cmd_bench(args, stage0, pa, work) or rc
    say('pa_o2_e2e: done（git=%s）' % meta['git'])
    return rc


if __name__ == '__main__':
    sys.exit(main())
