#!/usr/bin/env python3
# tools/selfhost_corpus_gaps.py -- R44 corpus1: tests/run 真语料 canonical 缺口桶 / 优先级 / 最小 repro
#
# 定位：只读分析工具。不修改 selfhost/*.py、不修改编译器；所有生成物写 --work
# （默认 build/r44-corpus-gaps，落在 .gitignore 的 build/ 下）。
#
# 扫描口径与 tools/selfhost_asm_diff.sh --corpus 完全同口径：
#   1) 固定 -O0 简化开关（ENV，见下）后跑 stage0 `ir -O0`；失败 -> stage0_skip（不计 rejected）；
#   2) 跑 pa_compiler canonical 全链；退出非 0 -> rejected，首行 stderr 记为首错；
#   3) 退出 0 -> accepted；再比 <out>.s.ir 与 stage0 IR、<out>.s 与 stage0 asm（逐字节）。
# 在首错之上补三件事：
#   A. 缺口桶：规则表把首错归到「需要补的一项 selfhost 能力」桶，按 用例数/预计工作量 排序；
#   B. 归因审计：用 CPython ast 机械核对桶对应构造是否真出现在源文件（evidence hit rate），
#      并统计「跨桶潜在影响面」（同一构造出现在多少个 rejected 文件里，供路线图预估）；
#   C. 最小 repro：每桶 1~2 只自包含小例，逐只跑 pa_compiler 验证首错确实落在该桶（--repro）。
#
# 用法（仓库根执行）：
#   python3 tools/selfhost_corpus_gaps.py [--stage0 build/lead/pyadamas] [--corpus tests/run]
#       [--pa-compiler PATH] [--work DIR] [--jobs N] [--limit N] [--rebuild] [--rescan]
#       [--json FILE] [--tsv FILE] [--md FILE] [--reps N] [--audit]
#   python3 tools/selfhost_corpus_gaps.py --classify-only   # 复用 work/scan.json，只重跑桶规则
#   python3 tools/selfhost_corpus_gaps.py --explain tests/run/01_basics.py
#   python3 tools/selfhost_corpus_gaps.py --repro           # 生成并验证每桶最小 repro
#
# R60（cov-triage）：补 R56-R59 新增首错文本的桶映射——原先落 B99 的 68 例
# （多继承/Enum 基类/del target/sorted keyword/模块类/file 方法/函数内类定义…）
# 归入既有 B01..B28；B25（with）此前没有 RULE_ORDER 入口（死桶），一并补上。
# 现状：535 rejected 全部可归因，B99=0；桶数 27。分桶口径/子族/依赖图见
# docs/arch/134-r60-corpus-triage.md。
# 注意：REPROS 列表仍是 R44 口径（未随 R56-R59 实现刷新，24 只现仅 10/24 命中，
# 其余已能 ACCEPT）；R61 若要当回归基线需按新子族重造。
#
# 退出码：0=正常；1=--repro 有归因不符；2=环境问题（stage0/corpus 缺失、pa_compiler 构建失败）。
from compiler_layout import source_path
import argparse
import ast
import concurrent.futures
import hashlib
import json
import os
import re
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST_DIR = os.path.join(ROOT, "src")
DEFAULT_STAGE0 = os.path.join(ROOT, 'build', 'lead', 'pyadamas')
DEFAULT_CORPUS = os.path.join(ROOT, 'tests', 'run')
DEFAULT_WORK = os.path.join(ROOT, 'build', 'r44-corpus-gaps')
CACHE_VERSION = 4
NL = chr(10)

# 与 tools/selfhost_asm_diff.sh 的 -O0 简化开关同口径（同 ENV 才可能 IR 逐字节）。
ENV = dict(os.environ)
ENV.update({
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0', 'PYADAMAS_EXIT_DEC_ELIDE': '0',
    'PYADAMAS_STR_INT_INLINE': '1', 'PYADAMAS_I2S_RANGE': '0',
    # R46：P2 运行期类型标签（tag ABI）尚未在 canonical 发射器建模；固定关掉让
    # ref 走同一确定性形态（与 EXIT_DEC_ELIDE=0 同类的简化开关口径）。
    'PYADAMAS_TYPE_TAGS': '0',
    # R70：生产默认 A2（CANON_IR_TEXT=0）不落 .ir；本工具对拍 <out>.ir，显式开契约模式。
    'CANON_IR_TEXT': '1',
})

# 拼接顺序的唯一来源 = tools/selfhost_manifest.py（R43 splitall 后 selfhost 全量拆段，
# canonical 拼接 = manifest --emit compiler：parser+asm+lower+pc）。本工具不内置拼接列表，
# splitall 再重排也自动跟随；只有旧树（R39-R42，无 manifest）才退回 LEGACY_* 兼容列表。
TOOLS_DIR = os.path.join(ROOT, 'tools')
LEGACY_SPLICE_ORDER = ['parser.py', 'asm_parse.py', 'asm_analysis.py', 'asm_emit.py', 'asm.py',
                       'lower_base.py', 'lower_expr.py', 'lower_stmt.py', 'pa_compiler.py']
LEGACY_CUT_BEFORE_MAIN = ('parser.py', 'asm.py')


# ---------------------------------------------------------------- 基础
def say(text=''):
    sys.stdout.write(str(text) + NL)
    sys.stdout.flush()


def read_text(path):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as f:
        return f.read()


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.write(text)


def sha16_text(text):
    return hashlib.sha256(text.encode('utf-8', 'surrogateescape')).hexdigest()[:16]


def sha16_file(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()[:16]


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def first_line(text):
    for ln in text.split(chr(10)):
        if ln.strip():
            return ln.strip()
    return ''


def run_cmd(argv, timeout=300, stdout_path=None):
    t0 = time.perf_counter()
    try:
        if stdout_path is not None:
            with open(stdout_path, 'wb') as fo:
                p = subprocess.run(argv, stdout=fo, stderr=subprocess.PIPE, env=ENV, timeout=timeout)
            out = b''
        else:
            p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=ENV, timeout=timeout)
            out = p.stdout
        err = p.stderr.decode('utf-8', 'replace')
        rc = p.returncode
    except subprocess.TimeoutExpired:
        rc, out, err = 124, b'', 'timeout'
    ms = int((time.perf_counter() - t0) * 1000.0)
    return rc, out, err, ms


def splice_source():
    # R43：唯一拼接源 tools/selfhost_manifest.py（--emit compiler）；旧树才走 LEGACY 列表。
    if TOOLS_DIR not in sys.path:
        sys.path.insert(0, TOOLS_DIR)
    try:
        import selfhost_manifest
    except ImportError:
        selfhost_manifest = None
    if selfhost_manifest is not None:
        try:
            src = selfhost_manifest.compiler_text()
        except OSError as e:
            sys.stderr.write('selfhost_manifest --emit compiler 失败: ' + str(e) + NL)
            sys.exit(2)
        segs = 0
        for g in selfhost_manifest.COMPILER_GROUPS:
            segs += len(selfhost_manifest.group_files(g))
        return src, 'manifest（' + str(segs) + ' 段）'
    parts = []
    for name in LEGACY_SPLICE_ORDER:
        path = source_path(name)
        if not os.path.isfile(path):
            sys.stderr.write('selfhost 拼接缺文件: ' + path + NL)
            sys.exit(2)
        text = read_text(path)
        if name in LEGACY_CUT_BEFORE_MAIN:
            keep = []
            for line in text.split(NL):
                if line == 'def main() -> int:':
                    break
                keep.append(line)
            text = NL.join(keep)
        parts.append(text)
    return NL.join(parts), 'legacy（R39 列表，旧树兼容）'


def build_pa_compiler(stage0, work, rebuild):
    src_text, splice_how = splice_source()
    if "cimport _pa_jobs as pa_jobs" in src_text:
        import selfhost_manifest
        selfhost_manifest.stage_jobs_abi(work)
        src_sha = sha16_text(src_text + read_text(selfhost_manifest.JOBS_ABI))
    else:
        src_sha = sha16_text(src_text)
    src_path = os.path.join(work, 'pa_compiler_src.py')
    exe = os.path.join(work, 'pa_compiler')
    meta_path = os.path.join(work, 'pc_meta.json')
    meta = {}
    if os.path.isfile(meta_path):
        try:
            meta = json.loads(read_text(meta_path))
        except ValueError:
            meta = {}
    stage0_abs = os.path.abspath(stage0)
    if (not rebuild) and os.path.isfile(exe) and meta.get('src_sha') == src_sha \
            and meta.get('stage0') == stage0_abs:
        say('[build ] 复用 pa_compiler: ' + exe + '（src_sha=' + src_sha +
            ', 行数=' + str(meta.get('lines', '?')) + ', 拼接源=' + splice_how + '）')
        return exe, meta
    write_text(src_path, src_text)
    rc, _out, err, ms = run_cmd([stage0, 'build', '-O1', '-o', exe, src_path], timeout=600)
    if rc != 0:
        sys.stderr.write('pa_compiler 构建失败（stage0 build -O1）：' + NL + err[:3000] + NL)
        sys.exit(2)
    meta = dict(exe=exe, src=src_path, src_sha=src_sha, stage0=stage0_abs,
                lines=len(src_text.split(NL)), splice=splice_how, build_ms=ms,
                built_at=time.strftime('%Y-%m-%dT%H:%M:%S'))
    write_text(meta_path, json.dumps(meta, ensure_ascii=False, indent=1))
    say('[build ] pa_compiler 构建完成: ' + str(meta['lines']) + ' 行, ' +
        str(ms) + ' ms, 拼接源=' + splice_how + ' -> ' + exe)
    return exe, meta


# ---------------------------------------------------------------- 语料扫描
def corpus_files(corpus, limit):
    names = sorted(n for n in os.listdir(corpus) if n.endswith('.py'))
    if limit and limit > 0:
        names = names[:limit]
    return [os.path.join(corpus, n) for n in names]


def corpus_fingerprint(files):
    h = hashlib.sha256()
    for path in files:
        st = os.stat(path)
        h.update((os.path.basename(path) + '|' + str(st.st_size) + '|' +
                  str(int(st.st_mtime)) + chr(10)).encode('utf-8', 'surrogateescape'))
    return h.hexdigest()[:16]


def scan_one(job):
    stage0, pc, name, src, outdir = job
    ref_ir = os.path.join(outdir, name + '.ref.ir')
    out_s = os.path.join(outdir, name + '.s')
    for p in (out_s, out_s + '.ir'):
        if os.path.exists(p):
            os.remove(p)
    rc, _out, err, st0_ms = run_cmd([stage0, 'ir', '-O0', src], timeout=180,
                                    stdout_path=ref_ir)
    if rc != 0:
        return dict(file=name, status='stage0_skip',
                    error=first_line(err) or '(no stderr)',
                    st0_ms=st0_ms, pa_ms=0, ir_ok=False, asm_ok=False)
    rc2, _out2, err2, pa_ms = run_cmd([pc, src, out_s, '--mode=canonical'], timeout=180)
    if rc2 != 0:
        return dict(file=name, status='rejected',
                    error=first_line(err2) or '(no stderr)',
                    st0_ms=st0_ms, pa_ms=pa_ms, ir_ok=False, asm_ok=False)
    ir_ok = False
    asm_ok = False
    ir_path = out_s + '.ir'
    if os.path.isfile(ir_path) and os.path.isfile(ref_ir):
        ir_ok = read_bytes(ir_path) == read_bytes(ref_ir)
    if ir_ok:
        rc3, outb, _err3, _ms3 = run_cmd([stage0, 'asm', '-O0', src], timeout=180)
        if rc3 == 0 and os.path.isfile(out_s):
            asm_ok = outb == read_bytes(out_s)
    return dict(file=name, status='accepted', error='',
                st0_ms=st0_ms, pa_ms=pa_ms, ir_ok=ir_ok, asm_ok=asm_ok)


def scan_corpus(corpus, stage0, pc, work, jobs, limit, rescan, pc_meta):
    files = corpus_files(corpus, limit)
    if not files:
        sys.stderr.write('语料目录没有 .py: ' + corpus + NL)
        sys.exit(2)
    fp = corpus_fingerprint(files)
    cache_path = os.path.join(work, 'scan.json')
    key = dict(version=CACHE_VERSION, stage0_sha=sha16_file(stage0),
               pc_sha=sha16_file(pc), corpus='', files=len(files), limit=limit)
    key['corpus'] = fp
    if (not rescan) and os.path.isfile(cache_path):
        try:
            cached = json.loads(read_text(cache_path))
        except ValueError:
            cached = {}
        if cached.get('key') == key and 'rows' in cached:
            say('[scan  ] 复用扫描缓存: ' + cache_path + '（files=' + str(len(cached['rows'])) +
                ', --rescan 可强制重扫）')
            return cached
    outdir = os.path.join(work, 'out')
    if os.path.isdir(outdir):
        for n in os.listdir(outdir):
            try:
                os.remove(os.path.join(outdir, n))
            except OSError:
                pass
    os.makedirs(outdir, exist_ok=True)
    say('[scan  ] files=' + str(len(files)) + ' jobs=' + str(jobs) +
        '  (stage0 ir 预筛 + pa_compiler canonical，逐字节 IR/asm 判定)')
    t0 = time.perf_counter()
    rows = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        futures = [ex.submit(scan_one, (stage0, pc, os.path.basename(f), f, outdir))
                   for f in files]
        for i, fut in enumerate(concurrent.futures.as_completed(futures), 1):
            rows.append(fut.result())
            if i % 100 == 0 or i == len(files):
                say('          进度 ' + str(i) + '/' + str(len(files)) +
                    '  ' + str(int(time.perf_counter() - t0)) + 's')
    wall_ms = int((time.perf_counter() - t0) * 1000.0)
    rows.sort(key=lambda r: r['file'])
    data = dict(key=key, rows=rows,
                timing=dict(scan_wall_ms=wall_ms,
                            stage0_sum_ms=sum(r['st0_ms'] for r in rows),
                            pa_sum_ms=sum(r['pa_ms'] for r in rows)))
    write_text(cache_path, json.dumps(data, ensure_ascii=False))
    return data

# ---------------------------------------------------------------- 缺口桶规则
# 桶 = 「需要补的一项 selfhost 能力」。规则按 RULE_ORDER 顺序匹配首错文本，首个命中即归属；
# 匹配前把数字规范化成 N（4 个字段 / 8 个字段不拆桶）。EFFORT_WEIGHT 仅用于排序，不是精确工时。
EFFORT_WEIGHT = {'S': 1, 'M': 2, 'L': 4, 'XL': 8}

BUCKETS = [
    dict(id='B01', title='缺注解形参/返回（推断缺口）', effort='XL', ev='construct',
         cap='lower 是「全注解驱动」；语料是 stage0 推断风格。需把 selfhost/typecheck.py 的推断结果接进 canonical lower，或建模 stage0 的 unknown 类型。',
         ref='stage0 IR 的 base type unknown（如 tests/run/11_closure.py 有 39 处 unknown）；docs/unknown-convergence-plan.md。',
         hints=['def ']),
    dict(id='B02', title='注解形态（显式但 ann_ty 不支持）', effort='L', ev='construct',
         cap='ann_ty 只认 int/bool/str/float/bytes/u64/big/list/dict/tuple/类；需补裸内建名（object/list/tuple/dict/set/Any）、union（X 或 None）、Optional/Callable/定宽别名/前置引用字符串。其中 Any/object 实为 unknown 类型建模（见 B01）。',
         ref='tests/run/04_containers.py 的 dict 注解、275_enablers.py 的 union 注解；stage0 check 对 Any 走 unknown Ty。',
         hints=['-> ', ': list[', ': dict[', ': tuple[', ': object', ': Any', ' | ']),
    dict(id='B03', title='from-import（模块成员表）', effort='M', ev='construct',
         cap='需模块成员声明表：from X import y 在 stage0 IR 里只登记全局（无 import IR），调用点直接发射 pa_<mod>_<fn>；dataclasses 已由 dc_expand_module 特判，其余全 fail-closed。',
         ref='stage0 ir -O0 上 from os.path import join 只出现 global g0 join : func(*str) -> str，无 import 指令；签名源 stdlib/sigs/*.pysig。',
         hints=['from ', 'import ']),
    dict(id='B04', title='import 模块（stdlib 模块/成员表）', effort='XL', ev='construct',
         cap='同 B03 的模块表，另需 import X 名字声明与模块属性/调用的类型+rt 调用映射（os/math/re/json/... 共 60+ 模块）。',
         ref='stage0 ir -O0 中 import 无 IR；math.gcd -> call.rt pa_math_gcd；os.path.join -> pa_os_path_join（实测 probe）。',
         hints=['import ']),
    dict(id='B05', title='类继承（布局/thunk）', effort='L', ev='construct',
         cap='prescan_classes 对 len(st.kids)>0 直接 fail-closed；需复刻 stage0 的单/多继承字段拼接、方法 thunk 与虚调用守卫。',
         ref='stage0 lower 的多继承 thunk（src/lower/）；tests/run/130_throw_class.py、164_stdlib_enum.py。',
         hints=['class ', '(']),
    dict(id='B06', title='类体/类对象特性（装饰器/字段默认值/类未构造）', effort='L', ev='construct',
         cap='需支持类体内非 AnnAssign/FUNCDEF 语句、类装饰器、字段默认值、只作为类型对象出现（need_class_obj）的类、field 目标等。',
         ref='tests/run/13_gc.py（implicit field）、164_stdlib_enum.py（类装饰器）。',
         hints=['class ', 'self.', ' = ']),
    dict(id='B07', title='async/await', effort='XL', ev='construct',
         cap='需复刻 stage0 协程/挂起 IR 形态（vthread/挂起点）；lower 现在遇 async 函数/方法直接 fail-closed。',
         ref='tests/run/118_suspend_expr.py、119_gen_except_suspend.py；docs/vthread-design.md。',
         hints=['async def', 'await ']),
    dict(id='B08', title='生成器 yield', effort='XL', ev='construct',
         cap='需生成器帧/挂起语义的 IR 形态；lower 无 yield 表达式与生成器函数建模。',
         ref='tests/run/174_gc_construct_roots.py、74_range_object.py（生成器表达式）。',
         hints=['yield']),
    dict(id='B09', title='嵌套函数/闭包', effort='XL', ev='construct',
         cap='需把闭包提升为堆函数对象 + 捕获变量布局（stage0 的 nested func lowering）；lower 仅在 f.idx==0 允许 FUNCDEF。',
         ref='tests/run/11_closure.py、220_vthread.py；stage0 IR 里闭包函数作为全局 func 值。',
         hints=['def ']),
    dict(id='B10', title='推导式/lambda/集合字面量', effort='L', ev='construct',
         cap='需 LC/SCGE/lambda/集合字面量的表达式级 lowering（现行 only list/tuple/dict 字面量）。',
         ref='tests/run/120_comp_lambda.py、69_container_eq.py（set）。',
         hints=['[', 'for ', 'lambda', '{']),
    dict(id='B11', title='f-string 转换（!r/!s/!a）', effort='S', ev='construct',
         cap='JoinedStr 已支持，但 FormattedValue 的 conversion 未建模（只差 !r/!s/!a 分支）。',
         ref='tests/run 中 f-string conversion 用例；stage0 IR 走 pa_repr/pa_str 转换。',
         hints=['f"', "f'"]),
    dict(id='B12', title='函数签名特性（默认值/关键字实参/kwonly/*args）', effort='L', ev='construct',
         cap='lower 要求参数全位置且无默认值；需建模默认值求值、关键字实参绑定、kwonly 与 *args/**kwargs。',
         ref='tests/run/03_functions.py、220_vthread.py。',
         hints=['def ', '= ']),
    dict(id='B13', title='内建函数/函数值调用面（range/zip/enumerate/…）', effort='L', ev='heuristic',
         cap='lower 的 expr_type CALL 只认白名单内建；range() 仅限 for 头部，范围对象/zip/enumerate/min/max/next/dict()/getattr 等作为值或调用均 fail-closed。',
         ref='tests/run/74_range_object.py（惰性 range 对象）；stage0 ir 的 range 走 pa_range_* rt 调用。',
         hints=['range(', 'zip(', 'enumerate(', 'min(', 'max(', 'next(', 'dict(', 'sorted(']),
    dict(id='B14', title='str/bytes 方法面', effort='M', ev='heuristic',
         cap='method_ret_ty 只覆盖部分 str/bytes 方法；需按 stage0 的方法表补返回类型与 rt 调用（rsplit/get/format/index/translate/…）。',
         ref='tests/run/04_containers.py（dict.get）、t_string.py。',
         hints=['.rsplit(', '.get(', '.format(', '.index(', '.encode(', '.decode(']),
    dict(id='B15', title='容器类型面（dict/list/tuple/set 元素类型与字面量）', effort='L', ev='heuristic',
         cap='容器类型/注解白名单窄（dict 值只允许 int/bool/str/类；list 元素不含 u64/bytes/big/set；空 dict 需注解）；需按 stage0 的完整容器类型矩阵补齐。',
         ref='tests/run/134_container_promote.py、231_float_dict.py。',
         hints=['dict[', 'list[', 'tuple[', ' = {}', ' = []']),
    dict(id='B16', title='迭代协议面（for 可迭代类型）', effort='L', ev='heuristic',
         cap='for 只接受 range/list/str/bytes/同构 tuple/dict；需补异构 tuple、dict 视图、list[tuple] 解包、生成器表达式等。',
         ref='stage0 for 的 iterable 类型检查（src/typecheck）；tests/run 中 for 元组解包用例。',
         hints=['for ']),
    dict(id='B17', title='print/repr/sorted/sum 的类型面', effort='M', ev='heuristic',
         cap='print 只支持标量与部分容器；需补 print(None)/list/dict/str 容器、repr/round big、sorted(list[str]/list[类])、sum(list[float]) 等。',
         ref='tests/run/01_basics.py 的 print(None)；stage0 的 pa_print_* 家族。',
         hints=['print(']),
    dict(id='B18', title='运算/转换/窄化矩阵', effort='L', ev='heuristic',
         cap='lower 显式要求静态类型：str*int、binary op on non-int、comparison on non-int、augassign rhs float、list[int]->list[float] 提升等均 fail-closed；需按 stage0 的 coerce 矩阵补。',
         ref='tests/run/134_container_promote.py（容器提升）；stage0 typecheck 的 coerce。',
         hints=[' * ', ' + ', ' += ', '<']),
    dict(id='B19', title='名字解析缺口（未知名/全局未绑定）', effort='L', ev='n/a',
         cap='lower 的 infer_targets 未覆盖的绑定形态（with-as、except-as、元组解包、global 声明外的绑定等）导致名字不在 env/全局表。',
         ref='tests/run/04_containers.py（a, b = 1, 2）。',
         hints=[' = ', 'with ', 'except ', 'global ']),
    dict(id='B20', title='类字段隐式类型推断（None join）', effort='L', ev='heuristic',
         cap='self.x = None / 非类构造初始化 的字段需要 stage0 的「未知类型 join」推断；lower 只支持显式注解字段与类构造初始化。',
         ref='tests/run/13_gc.py、160_gc_scan_narrow.py；stage0 IR 的 implicit field 形态。',
         hints=['self.', '= None']),
    dict(id='B21', title='C 互操作（cimport/struct/指针）', effort='XL', ev='construct',
         cap='pyadamas host 扩展：cimport 模块、struct 定义、ptr/union/array 类型与 C ABI 调用；pa 编译器只建模纯 Python 子集。',
         ref='tests/run/101_cimport_struct.py、104_cstruct.py、110_ptr_deref.py；docs/cstruct-abs.md 类文档。',
         hints=['cimport ', 'struct ', 'ptr[']),
    dict(id='B22', title='语句特性（match/del/切片赋值/多目标）', effort='L', ev='construct',
         cap='语句级形态缺口：match 语句、del 语句、切片赋值目标（LABELED）、非名字 for/赋值目标等。',
         ref='tests/run/38_match.py、17_slice_assign.py、493_slice_semantics.py。',
         hints=['match ', 'del ', '] = ', 'for ']),
    dict(id='B23', title='异常控制流（finally/跨异常区跳转）', effort='L', ev='heuristic',
         cap='finally 中的 early exit 与跨异常区 break/continue 未建模（stage0 用 landing pad/cleanup 链表达）。',
         ref='tests/run 中 try/finally return 用例；docs/zero-cost-exceptions.md。',
         hints=['try:', 'finally:', 'except']),
    dict(id='B24', title='多目标/解包赋值推断', effort='M', ev='construct',
         cap='infer_targets 只处理单 Name 目标；元组/列表解包赋值的目标类型未推断，后续使用即 unknown name。',
         ref='tests/run/04_containers.py: a, b = 1, 2。',
         hints=[' = ', ',']),
    dict(id='B25', title='with 语句/上下文管理器', effort='L', ev='construct',
         cap='with-as 的上下文管理器求值/__enter__/__exit__ lowering 未建模（with 目标名字也进不了 env）。',
         ref='stage0 IR 的 cleanup 链；tests/run 中 with open(...) as f 用例。',
         hints=['with ']),
    dict(id='B26', title='语言扩展（go/vthread/t-string/定宽类型）', effort='XL', ev='construct',
         cap='pyadamas host 扩展：go 表达式（vthread）、t-string（PEP 750 Template）、定宽 int 别名等；pa 编译器未建模。',
         ref='tests/run/228_vthread_drain.py、t_string.py；docs/vthread-design.md。',
         hints=['go ', 't"', 'u64', 'i64']),
    dict(id='B27', title='canonical 自洽检查失败（类布局/顺序漂移）', effort='L', ev='n/a',
         cap='pa lower 自己的 canonical 前置断言（类数/类序/类字段表）与 stage0 侧不一致时 fail-closed。',
         ref='selfhost/pa_compiler.py 的 canonical: class count/order mismatch。',
         hints=['class ']),
    dict(id='B28', title='未建模常量/字面量（complex 等，走 Python 异常）', effort='M', ev='n/a',
         cap='lower 内对字面量做 int() 等转换时抛标准库 ValueError（未按 fail-closed 规范），需补 complex/imaginary 字面量与常量解析。',
         ref='tests/run/428_join_complex.py（1j 字面量）。',
         hints=['1j', 'j']),
    dict(id='B29', title='sys/time 内建模块成员面', effort='M', ev='n/a',
         cap='import sys/time 被特判放行，但成员表只覆盖 argv/stdout/stderr/perf_counter 等少数；需补 sys.float_info/recursionlimit、time.localtime/struct_time 等。',
         ref='tests/run/sys_float_info.py、time_struct_time.py、native_sigs_members2.py。',
         hints=['sys.', 'time.']),
    dict(id='B99', title='未归因（需人工补规则）', effort='M', ev='n/a',
         cap='规则表未覆盖的首错文本；应补 RULE_ORDER 或人工判定。',
         ref='--explain 单文件查看。',
         hints=[]),
]

RULE_ORDER = [
    ('B21', [('prefix', 'statement leaf CImport'), ('prefix', 'statement kind STRUCTDEF'),
             ('prefix', 'statement leaf STRUCTDEF'), ('contains', 'cimport'),
             ('exact', 'unknown name c'), ('exact', 'unknown name cstdio'),
             ('exact', 'unknown name clib')]),
    # R60：R56-R59 新增首错文本的补映射（只影响原先落 B99 的用例；B90 序号不复用）。
    ('B01', [('exact', 'annotation'), ('prefix', 'isinstance of '),
             ('prefix', 'cannot infer type of global ')]),
    ('B02', [('prefix', 'annotation '), ('prefix', 'parameter annotation count mismatch'),
             ('prefix', 'non-int parameter type'), ('prefix', 'non-int return type'),
             ('prefix', 'method return type'), ('prefix', 'unsupported annotation')]),
    ('B03', [('prefix', 'from-import')]),
    ('B04', [('prefix', 'import '), ('prefix', 'module class '),
             ('prefix', '原生模块类 '), ('prefix', 'native 调用实参类型 ')]),
    ('B29', [('prefix', 'sys.'), ('prefix', 'time.')]),
    ('B05', [('prefix', 'class inheritance'), ('prefix', 'dataclass inheritance'),
             ('exact', 'multiple inheritance'), ('prefix', 'class base expression'),
             ('prefix', 'class base ')]),
    ('B07', [('exact', 'async function'), ('exact', 'async method')]),
    ('B08', [('prefix', 'expr bin Yield'), ('prefix', 'statement kind Yield'),
             ('prefix', 'statement leaf Yield'), ('prefix', 'next() on ')]),
    ('B09', [('prefix', 'nested function definition'),
             ('exact', 'class definition inside function')]),
    ('B11', [('prefix', 'f-string')]),
    ('B12', [('exact', 'default parameter value'), ('exact', 'method default parameter value'),
             ('exact', 'keyword argument'), ('exact', 'method keyword argument'),
             ('exact', 'print keyword argument'), ('prefix', 'print keyword argument '),
             ('prefix', 'keyword-only parameter'),
             ('prefix', '*args'), ('prefix', '**kwargs')]),
    ('B13', [('prefix', 'call to unknown function '), ('exact', 'call func shape'),
             ('exact', 'indirect call'), ('contains', 'callable value'),
             ('prefix', 'unbound method '), ('prefix', 'type() on ')]),
    ('B26', [('exact', 'expr bin Go'), ('exact', 'attribute on str')]),
    ('B14', [('prefix', 'method call .'), ('prefix', 'bytes method .'), ('prefix', 'method '),
             ('prefix', 'dict.get '), ('prefix', 'file method .'), ('prefix', 'file.write('),
             ('prefix', 'open path type ')]),
    ('B15', [('prefix', 'dict key/value type'), ('prefix', 'append value type'),
             ('prefix', 'list literal element type'), ('prefix', 'list element type '),
             ('prefix', 'empty dict without annotation'), ('prefix', 'empty tuple literal'),
             ('prefix', 'dict annotation shape'), ('prefix', 'subscript base type'),
             ('prefix', 'slice of '), ('prefix', 'empty list'), ('prefix', 'append '),
             ('prefix', 'tuple index'), ('prefix', 'attribute on '),
             ('contains', 'type mismatch')]),
    ('B16', [('prefix', 'for iterable type '), ('prefix', 'iterable type ')]),
    ('B17', [('prefix', 'print('), ('prefix', 'sorted on '), ('prefix', 'sum on '),
             ('prefix', 'round on '), ('prefix', 'repr on '),
             ('prefix', 'sorted keyword'), ('exact', 'sum argument count'),
             ('prefix', 'print sequence element ')]),
    ('B18', [('prefix', 'binary op '), ('prefix', 'comparison on non-int'),
             ('prefix', 'comparison str with '), ('prefix', 'truth value of '),
             ('prefix', 'ifexp branch types '), ('prefix', 'unary not '), ('prefix', 'str() on '),
             ('prefix', 'unary -'), ('prefix', 'unary op '), ('prefix', 'augassign '),
             ('prefix', 'boolop '), ('prefix', 'coerce '), ('prefix', 'str index type'),
             ('prefix', 'subscript index type'), ('prefix', 'bitwise op '),
             ('prefix', 'abs argument'), ('prefix', 'round argument'),
             ('prefix', 'slice index')]),
    ('B20', [('prefix', 'implicit field ')]),
    ('B22', [('prefix', 'statement kind '), ('prefix', 'statement leaf '),
             ('exact', 'statement Delete'), ('exact', 'del target'),
             ('exact', 'non-name for target'), ('exact', 'non-name augassign target'),
             ('exact', 'expression kind LABELED')]),
    ('B23', [('prefix', 'early exit through finally'), ('prefix', 'break crossing'),
             ('prefix', 'continue crossing'),
             ('prefix', 'except of non-builtin exception '),
             ('exact', 'legacy try/finally')]),
    ('B25', [('prefix', 'with requires a class instance')]),
    ('B10', [('prefix', 'expression kind '), ('prefix', 'expr bin '), ('prefix', 'expr leaf ')]),
    ('B19', [('prefix', 'unknown name '), ('prefix', 'assignment to unknown global'),
             ('prefix', 'augassign to unknown global')]),
    ('B24', [('prefix', 'assignment target')]),
    ('B06', [('prefix', 'class body statement'), ('prefix', 'class decorator'),
             ('prefix', 'field default value'), ('prefix', 'method decorator'),
             ('prefix', 'class not prescanned'), ('prefix', 'duplicate class'),
             ('prefix', 'field target'), ('prefix', 'method without self'),
             ('contains', 'is never constructed'), ('contains', 'is not a field')]),
    ('B27', [('prefix', 'canonical: ')]),
    ('B28', [('contains', 'invalid literal'), ('exact', 'non-ascii bytes literal')]),
]

BUILTIN_VALUE_NAMES = set('int float str bool bytes dict list set tuple object range type None'.split())


def strip_pc_prefix(first_err):
    text = first_err.strip()
    for pref in ('pa_compiler: unsupported: ', 'pa_compiler: '):
        if text.startswith(pref):
            return text[len(pref):].strip()
    return text


def normalized_detail(detail):
    return ''.join('N' if c.isdigit() else c for c in detail)


def refine_bucket(bucket, detail, feats):
    if bucket not in ('B21', 'B26', 'B99') and (feats.get('cimport_lines') or feats.get('ptr_lines')):
        if bucket in ('B02', 'B13', 'B15', 'B18', 'B19'):
            return 'B21'
    if bucket == 'B19' and detail.startswith('unknown name '):
        nm = detail[len('unknown name '):].strip()
        if nm in ('c', 'cstdio', 'clib'):
            return 'B21'
        if nm in BUILTIN_VALUE_NAMES:
            return 'B13'
        if nm in feats.get('multi_target_names', ()):
            return 'B24'
        if nm in feats.get('with_targets', ()):
            return 'B25'
        if nm in feats.get('except_targets', ()):
            return 'B23'
    if bucket == 'B13' and detail.startswith('call to unknown function '):
        nm = detail[len('call to unknown function '):].strip()
        if nm in feats.get('nested_func_names', ()):
            return 'B09'
    return bucket


def classify_detail(first_err, feats):
    detail = strip_pc_prefix(first_err)
    norm = normalized_detail(detail)
    bucket = 'B99'
    for bid, matchers in RULE_ORDER:
        hit = False
        for kind, text in matchers:
            if kind == 'exact' and norm == text:
                hit = True
            elif kind == 'prefix' and norm.startswith(text):
                hit = True
            elif kind == 'contains' and text in norm:
                hit = True
            if hit:
                break
        if hit:
            bucket = bid
            break
    return refine_bucket(bucket, detail, feats), detail


# ---------------------------------------------------------------- AST 归因证据
SAFE_CALL_NAMES = set('int float str bool bytes print len abs sum sorted repr format ord chr open list'.split())
METHOD_POOL = set('rsplit get format index translate rindex partition popitem is_integer'.split())
METHOD_POOL |= set('as_integer_ratio copy items keys values join split strip lstrip rstrip find rfind replace'.split())
METHOD_POOL |= set('startswith endswith lower upper isdigit isalpha insert remove sort reverse count encode decode'.split())
METHOD_POOL |= set('hex capitalize isascii setdefault update clear pop extend append'.split())


def unparse(node):
    try:
        return ast.unparse(node)
    except Exception:
        return '?'


def ann_kind(node, class_names):
    if node is None:
        return 'none'
    if isinstance(node, ast.Name):
        if node.id in ('int', 'bool', 'str', 'float', 'bytes', 'u64', 'big', 'None') or node.id in class_names:
            return 'known'
        return 'bare'
    if isinstance(node, ast.Attribute):
        return 'attr'
    if isinstance(node, ast.Subscript):
        base = node.value
        if isinstance(base, ast.Name) and base.id in ('list', 'dict', 'tuple'):
            return 'container'
        return 'sub'
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.BitOr):
        return 'union'
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return 'const'
    return 'other'


def target_names(node, out):
    if isinstance(node, ast.Name):
        out.append(node.id)
    elif isinstance(node, (ast.Tuple, ast.List)):
        for e in node.elts:
            target_names(e, out)
    elif isinstance(node, ast.Starred):
        target_names(node.value, out)


def print_arg_kind(arg):
    if isinstance(arg, ast.Constant) and arg.value is None:
        return 'none'
    if isinstance(arg, (ast.List, ast.Dict, ast.Set, ast.Tuple, ast.ListComp, ast.SetComp, ast.DictComp)):
        return 'display'
    if isinstance(arg, ast.Name):
        return 'name'
    return 'other'


def ast_features(path):
    feats = dict(parse_ok=False, parse_error='', nonannot_params=[], annot_bad=[], imports=[],
                 from_imports=[], class_bases=[], class_extra=[], decorated_classes=[],
                 field_defaults=[], async_defs=[], yields=[], nested_defs=[],
                 comprehensions=[], lambdas=[], set_literals=[], fstr_conv=[],
                 default_params=[], kwonly=[], varargs=[], unknown_calls=[], attr_calls=[],
                 for_iters=[], print_calls=[], slice_assigns=[], dels=[], matches=[],
                 multi_targets=[], multi_target_names=[], withs=[], with_targets=[],
                 except_targets=[], class_names=[], func_names=[], nested_func_names=[],
                 container_risk=[], container_lit_noann=[], implicit_none=[],
                 try_finally_returns=[], cimport_lines=[], go_lines=[], tstring_lines=[],
                 call_kwargs=[], append_calls=[], list_mixed=[], container_names=[],
                 class_fields={}, class_methods={}, instance_types={}, bad_attr=[],
                 never_constructed=[], ops_risky=[], for_iters_risky=[],
                 tuple_vars=[], dict_vars=[], builtin_risky_calls=[], multi_for_targets=[],
                 str_vars=[], ptr_lines=[])
    src = read_text(path)
    for ln in src.split(NL):
        s = ln.strip()
        if 'cimport' in s:
            feats['cimport_lines'].append(s)
        if s.startswith('go '):
            feats['go_lines'].append(s)
        if s.startswith('t') and chr(34) in s:
            feats['tstring_lines'].append(s)
        if 'ptr[' in s or s.startswith('struct '):
            feats['ptr_lines'].append(s)
    try:
        tree = ast.parse(src)
    except Exception as e:
        feats['parse_error'] = str(e).split(NL)[0]
        return feats
    feats['parse_ok'] = True
    class_names = set()
    func_names = set()
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            class_names.add(node.name)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            func_names.add(node.name)
    feats['class_names'] = sorted(class_names)
    feats['func_names'] = sorted(func_names)
    imported_names = set()
    parents = {}
    nodes = list(ast.walk(tree))
    for node in nodes:
        for ch in ast.iter_child_nodes(node):
            parents[ch] = node
    def func_parent(n):
        p = parents.get(n)
        while p is not None:
            if isinstance(p, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                return True
            p = parents.get(p)
        return False
    for node in nodes:
        line = getattr(node, 'lineno', 0)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if isinstance(node, ast.AsyncFunctionDef):
                feats['async_defs'].append(line)
            if func_parent(node):
                feats['nested_defs'].append(line)
                feats['nested_func_names'].append(node.name)
            allargs = list(node.args.posonlyargs) + list(node.args.args)
            for a in allargs:
                if a.annotation is None:
                    feats['nonannot_params'].append((line, node.name, a.arg))
                else:
                    k = ann_kind(a.annotation, class_names)
                    if k in ('bare', 'sub', 'union', 'const', 'attr', 'other'):
                        feats['annot_bad'].append((line, k, unparse(a.annotation)))
                    elif isinstance(a.annotation, ast.Name) and a.annotation.id in class_names:
                        feats['instance_types'][a.arg] = a.annotation.id
            for a in node.args.kwonlyargs:
                if a.annotation is not None:
                    k = ann_kind(a.annotation, class_names)
                    if k in ('bare', 'sub', 'union', 'const', 'attr', 'other'):
                        feats['annot_bad'].append((line, k, unparse(a.annotation)))
            if node.returns is not None:
                k = ann_kind(node.returns, class_names)
                if k in ('bare', 'sub', 'union', 'const', 'attr', 'other'):
                    feats['annot_bad'].append((line, k, unparse(node.returns)))
            if node.args.defaults or node.args.kw_defaults:
                feats['default_params'].append((line, node.name))
            if node.args.kwonlyargs:
                feats['kwonly'].append(line)
            if node.args.vararg is not None or node.args.kwarg is not None:
                feats['varargs'].append(line)
        elif isinstance(node, ast.AnnAssign):
            k = ann_kind(node.annotation, class_names)
            if k in ('bare', 'sub', 'union', 'const', 'attr', 'other'):
                feats['annot_bad'].append((line, k, unparse(node.annotation)))
            if k == 'container':
                txt = unparse(node.annotation)
                if 'float' in txt or 'list[' in txt or 'dict[' in txt or 'tuple[' in txt:
                    feats['container_risk'].append((line, txt))
                if txt.startswith('tuple['):
                    feats['tuple_vars'].append(unparse(node.target))
                if txt.startswith('dict['):
                    feats['dict_vars'].append(unparse(node.target))
            if k == 'known' and isinstance(node.annotation, ast.Name) and node.annotation.id in class_names:
                if isinstance(node.target, ast.Name):
                    feats['instance_types'][node.target.id] = node.annotation.id
            if k == 'container' and isinstance(node.target, ast.Name):
                feats['container_names'].append(node.target.id)
            if k == 'known' and isinstance(node.annotation, ast.Name) and node.annotation.id == 'str' and isinstance(node.target, ast.Name):
                feats['str_vars'].append(node.target.id)
            if node.value is not None:
                parent = parents.get(node)
                if isinstance(parent, ast.ClassDef):
                    feats['field_defaults'].append((line, unparse(node.target)))
        elif isinstance(node, ast.Import):
            mods = [a.name for a in node.names]
            if any(m not in ('sys', 'time') for m in mods):
                feats['imports'].append((line, ','.join(mods)))
            for a in node.names:
                imported_names.add((a.asname or a.name).split('.')[0])
        elif isinstance(node, ast.ImportFrom):
            mods = [a.name for a in node.names]
            is_dc = (node.module == 'dataclasses' and any(n == 'dataclass' for n in mods))
            if not is_dc:
                feats['from_imports'].append((line, str(node.module), ','.join(mods)))
            for a in node.names:
                imported_names.add(a.asname or a.name)
        elif isinstance(node, ast.ClassDef):
            if node.bases:
                feats['class_bases'].append((line, node.name, ','.join(unparse(b) for b in node.bases)))
            if node.decorator_list:
                feats['decorated_classes'].append(line)
            flds = []
            mets = []
            for st2 in node.body:
                if isinstance(st2, ast.AnnAssign) and isinstance(st2.target, ast.Name):
                    flds.append(st2.target.id)
                if isinstance(st2, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    mets.append(st2.name)
            feats['class_fields'][node.name] = flds
            feats['class_methods'][node.name] = mets
            for st in node.body:
                if isinstance(st, (ast.AnnAssign, ast.FunctionDef, ast.AsyncFunctionDef, ast.Pass)):
                    continue
                if isinstance(st, ast.Expr) and isinstance(st.value, ast.Constant):
                    continue
                feats['class_extra'].append((getattr(st, 'lineno', 0), unparse(st)[:60]))
        elif isinstance(node, ast.Assign):
            names = []
            for tg in node.targets:
                if isinstance(tg, (ast.Tuple, ast.List)):
                    target_names(tg, names)
                    if names:
                        feats['multi_targets'].append((line, ','.join(names)))
                if isinstance(tg, ast.Subscript):
                    sl = tg.slice
                    if isinstance(sl, ast.Slice):
                        feats['slice_assigns'].append(line)
                if isinstance(tg, ast.Name) and isinstance(node.value, (ast.Dict, ast.Set)):
                    feats['container_lit_noann'].append((line, unparse(node.value)[:40]))
                if isinstance(tg, ast.Name) and isinstance(node.value, (ast.List, ast.Dict, ast.Set)):
                    feats['container_names'].append(tg.id)
                if isinstance(tg, ast.Name) and isinstance(node.value, ast.Tuple):
                    feats['tuple_vars'].append(tg.id)
                if isinstance(tg, ast.Name) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                    feats['str_vars'].append(tg.id)
                if isinstance(tg, ast.Name) and isinstance(node.value, ast.Dict):
                    feats['dict_vars'].append(tg.id)
                if isinstance(tg, ast.Name) and isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name) and node.value.func.id in class_names:
                    feats['instance_types'][tg.id] = node.value.func.id
                if isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name) and tg.value.id == 'self':
                    if isinstance(node.value, ast.Constant) and node.value.value is None:
                        feats['implicit_none'].append((line, unparse(tg)))
            for nm in names:
                if nm not in feats['multi_target_names']:
                    feats['multi_target_names'].append(nm)
        elif isinstance(node, ast.AugAssign):
            tg = node.target
            if isinstance(tg, ast.Subscript) and isinstance(tg.slice, ast.Slice):
                feats['slice_assigns'].append(line)
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, float):
                feats['ops_risky'].append((line, 'augassign_float'))
            if isinstance(tg, ast.Name) and tg.id in feats['str_vars']:
                feats['ops_risky'].append((line, 'augassign_str'))
            if isinstance(tg, ast.Attribute) and isinstance(tg.value, ast.Name) and tg.value.id == 'self':
                if isinstance(node.value, ast.Constant) and node.value.value is None:
                    feats['implicit_none'].append((line, unparse(tg)))
        elif isinstance(node, ast.Yield) or isinstance(node, ast.YieldFrom):
            feats['yields'].append(line)
        elif isinstance(node, (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)):
            feats['comprehensions'].append((line, type(node).__name__))
        elif isinstance(node, ast.Set):
            feats['set_literals'].append(line)
        elif isinstance(node, ast.List):
            kinds = set()
            for e in node.elts:
                if isinstance(e, ast.Constant):
                    kinds.add(type(e.value).__name__)
                else:
                    kinds.add('expr')
            if len(kinds) > 1:
                feats['list_mixed'].append((line, ','.join(sorted(kinds))))
        elif isinstance(node, ast.Lambda):
            feats['lambdas'].append(line)
        elif isinstance(node, ast.FormattedValue):
            if node.conversion is not None and node.conversion != -1:
                feats['fstr_conv'].append(line)
        elif isinstance(node, ast.Call):
            fn = node.func
            if isinstance(fn, ast.Name):
                nm = fn.id
                if nm not in func_names and nm not in class_names and nm not in imported_names and nm not in SAFE_CALL_NAMES:
                    feats['unknown_calls'].append((line, nm))
                if nm == 'print' and node.args:
                    feats['print_calls'].append((line, print_arg_kind(node.args[0]), unparse(node.args[0])[:40]))
            elif isinstance(fn, ast.Attribute):
                feats['attr_calls'].append((line, fn.attr))
            if node.keywords:
                feats['call_kwargs'].append(line)
            if isinstance(fn, ast.Attribute) and fn.attr == 'append':
                feats['append_calls'].append(line)
        elif isinstance(node, ast.For):
            feats['for_iters'].append((line, unparse(node.iter)[:50], unparse(node.target)[:30]))
            if isinstance(node.target, (ast.Tuple, ast.List)):
                feats['multi_for_targets'].append(line)
            it = node.iter
            rk = 0
            if isinstance(it, ast.Call) and isinstance(it.func, ast.Name) and it.func.id in ('zip', 'enumerate', 'map', 'filter', 'dict', 'set', 'sorted', 'reversed'):
                rk = 1
            if isinstance(it, ast.Attribute) and it.attr in ('items', 'keys', 'values'):
                rk = 1
            if rk:
                feats['for_iters_risky'].append((line, unparse(it)[:40]))
        elif isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Mult):
                for side in (node.left, node.right):
                    if isinstance(side, ast.Constant) and isinstance(side.value, str):
                        feats['ops_risky'].append((line, 'str*int'))
                        break
            if isinstance(node.op, ast.BitOr) and isinstance(node.left, ast.Name) and isinstance(node.right, ast.Name):
                if node.left.id in feats['dict_vars'] and node.right.id in feats['dict_vars']:
                    feats['ops_risky'].append((line, 'dict_union'))
        elif isinstance(node, ast.UnaryOp):
            if isinstance(node.op, ast.UAdd):
                feats['ops_risky'].append((line, 'unary_plus'))
        elif isinstance(node, ast.BoolOp):
            bkinds = set()
            for bv in node.values:
                if isinstance(bv, ast.Constant):
                    bkinds.add(type(bv.value).__name__)
            if len(bkinds) > 1:
                feats['ops_risky'].append((line, 'boolop_mixed'))
        elif isinstance(node, ast.Delete):
            feats['dels'].append(line)
        elif isinstance(node, ast.Match):
            feats['matches'].append(line)
        elif isinstance(node, ast.With):
            feats['withs'].append(line)
            for item in node.items:
                if isinstance(item.optional_vars, ast.Name):
                    feats['with_targets'].append(item.optional_vars.id)
        elif isinstance(node, ast.ExceptHandler):
            if node.name:
                feats['except_targets'].append(node.name)
        elif isinstance(node, ast.Try):
            if node.finalbody:
                has_ret = False
                for st in ast.walk(ast.Module(body=node.body, type_ignores=[])):
                    if isinstance(st, ast.Return):
                        has_ret = True
                        break
                if has_ret:
                    feats['try_finally_returns'].append(line)
    called = set()
    used = set()
    for node in nodes:
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
            called.add(node.func.id)
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
    for cn in sorted(class_names):
        if cn not in called and cn in used:
            feats['never_constructed'].append(cn)
    for node in nodes:
        if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Load) and isinstance(node.value, ast.Name):
            cn2 = feats['instance_types'].get(node.value.id)
            if cn2:
                allowed = set(feats['class_fields'].get(cn2, [])) | set(feats['class_methods'].get(cn2, []))
                if node.attr not in allowed:
                    feats['bad_attr'].append((getattr(node, 'lineno', 0), node.value.id + '.' + node.attr))
    for node in nodes:
        if isinstance(node, ast.Compare):
            vals = [node.left] + list(node.comparators)
            kinds2 = set()
            for v in vals:
                if isinstance(v, ast.Constant):
                    kinds2.add(type(v.value).__name__)
            if 'str' in kinds2 and (('int' in kinds2) or ('float' in kinds2)):
                feats['ops_risky'].append((getattr(node, 'lineno', 0), 'compare_mixed'))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ('sorted', 'sum', 'repr', 'round') and node.args:
            a0 = node.args[0]
            risky2 = 0
            if isinstance(a0, ast.Name) and a0.id in feats['container_names']:
                risky2 = 1
            if isinstance(a0, (ast.Call, ast.Subscript, ast.Attribute)):
                risky2 = 1
            if risky2:
                feats['builtin_risky_calls'].append((getattr(node, 'lineno', 0), node.func.id))
    return feats


def evidence_for(bucket, feats):
    if bucket == 'B21':
        if feats['cimport_lines']:
            return ('hit', feats['cimport_lines'][0][:60])
        if not feats['parse_ok']:
            return ('hit', '源文件非 CPython 语法: ' + feats['parse_error'][:60])
        return ('miss', '')
    if bucket == 'B26':
        if feats['go_lines']:
            return ('hit', feats['go_lines'][0][:60])
        if feats['tstring_lines']:
            return ('hit', feats['tstring_lines'][0][:60])
        return ('miss', '')
    if not feats['parse_ok']:
        return ('n/a', '源文件非 CPython 语法: ' + feats['parse_error'][:50])
    checks = {
        'B01': 'nonannot_params',
        'B02': 'annot_bad',
        'B03': 'from_imports',
        'B04': 'imports',
        'B05': 'class_bases',
        'B07': 'async_defs',
        'B08': 'yields',
        'B09': 'nested_defs',
        'B11': 'fstr_conv',
        'B13': 'unknown_calls',
        'B24': 'multi_targets',
        'B25': 'withs',
    }
    if bucket in checks:
        items = feats.get(checks[bucket]) or []
        if items:
            return ('hit', str(items[0])[:70])
        return ('miss', '')
    if bucket == 'B12':
        for key in ('default_params', 'kwonly', 'varargs', 'call_kwargs'):
            items = feats.get(key) or []
            if items:
                return ('hit', key + '=' + str(items[0])[:40])
        return ('miss', '')
    if bucket == 'B22':
        for key in ('dels', 'matches', 'slice_assigns', 'multi_for_targets'):
            items = feats.get(key) or []
            if items:
                return ('hit', key + '=' + str(items[0])[:40])
        return ('miss', '')
    if bucket == 'B06':
        for key in ('class_extra', 'decorated_classes', 'field_defaults',
                    'never_constructed', 'bad_attr'):
            items = feats.get(key) or []
            if items:
                return ('hit', key + '=' + str(items[0])[:50])
        return ('miss', '')
    if bucket == 'B10':
        for key in ('comprehensions', 'lambdas', 'set_literals'):
            items = feats.get(key) or []
            if items:
                return ('hit', key + '=' + str(items[0])[:50])
        return ('miss', '')
    if bucket == 'B14':
        for item in (feats.get('attr_calls') or []):
            if item[1] in METHOD_POOL:
                return ('hit', '.' + item[1] + '()@' + str(item[0]))
        return ('miss', '')
    if bucket == 'B15':
        for key in ('container_risk', 'container_lit_noann', 'append_calls', 'list_mixed'):
            items = feats.get(key) or []
            if items:
                return ('hit', key + '=' + str(items[0])[:50])
        return ('miss', '')
    if bucket == 'B17':
        for item in (feats.get('print_calls') or []):
            if item[1] in ('none', 'display'):
                return ('hit', 'print(' + item[2] + ')@' + str(item[0]))
            if item[1] == 'name' and item[2] in feats.get('container_names', ()):
                return ('hit', 'print(' + item[2] + ')@' + str(item[0]))
        items = feats.get('builtin_risky_calls') or []
        if items:
            return ('hit', items[0][1] + '@' + str(items[0][0]))
        return ('miss', '')
    if bucket == 'B20':
        items = feats.get('implicit_none') or []
        if items:
            return ('hit', str(items[0])[:60])
        return ('miss', '')
    if bucket == 'B23':
        items = feats.get('try_finally_returns') or []
        if items:
            return ('hit', 'try/finally return@' + str(items[0]))
        return ('miss', '')
    if bucket == 'B16':
        risky = set(feats.get('tuple_vars', [])) | set(feats.get('dict_vars', [])) | set(feats.get('container_names', []))
        for item in (feats.get('for_iters') or []):
            txt0 = str(item[1])
            base = txt0.split('[')[0].split('.')[0].strip()
            if base in risky or 'items()' in txt0 or 'keys()' in txt0 or 'values()' in txt0:
                return ('hit', 'for ' + txt0[:60])
        items = feats.get('for_iters_risky') or []
        if items:
            return ('hit', 'for ' + str(items[0])[:60])
        return ('miss', '')
    if bucket == 'B18':
        items = feats.get('ops_risky') or []
        if items:
            return ('hit', str(items[0])[:60])
        return ('miss', '')
    return ('n/a', '需类型推断/人工判定')


# ---------------------------------------------------------------- 报告
def git_info():
    head = ''
    branch = ''
    try:
        p = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--short', 'HEAD'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        head = p.stdout.decode('utf-8', 'replace').strip()
        p = subprocess.run(['git', '-C', ROOT, 'rev-parse', '--abbrev-ref', 'HEAD'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        branch = p.stdout.decode('utf-8', 'replace').strip()
    except OSError:
        pass
    return head, branch


def build_report(scan_data, corpus, args, pc_meta, stage0):
    rows = scan_data['rows']
    feats = {}
    for r in rows:
        feats[r['file']] = ast_features(os.path.join(corpus, r['file']))
    rejected = [r for r in rows if r['status'] == 'rejected']
    accepted = [r for r in rows if r['status'] == 'accepted']
    skipped = [r for r in rows if r['status'] == 'stage0_skip']
    bmap = {}
    for spec in BUCKETS:
        b = dict(spec)
        b.update(files=[], reps=[], count=0, score=0.0, weight=1,
                 evidence_hit=0, evidence_miss=0, evidence_na=0, idiom_all=0,
                 cum_accepted=0)
        bmap[b['id']] = b
    for r in rejected:
        f = feats[r['file']]
        bid, detail = classify_detail(r['error'], f)
        r['bucket'] = bid
        r['detail'] = detail
        bmap[bid]['files'].append(r['file'])
    for r in accepted:
        r['bucket'] = 'ACCEPT'
        r['detail'] = ''
    for r in skipped:
        r['bucket'] = 'STAGE0-SKIP'
        r['detail'] = strip_pc_prefix(r['error'])
    for b in bmap.values():
        b['files'].sort()
        b['count'] = len(b['files'])
        b['reps'] = b['files'][:max(args.reps, 1)]
        hit = miss = na = 0
        for fn in b['files']:
            st, _smp = evidence_for(b['id'], feats[fn])
            if st == 'hit':
                hit += 1
            elif st == 'miss':
                miss += 1
            else:
                na += 1
        b['evidence_hit'] = hit
        b['evidence_miss'] = miss
        b['evidence_na'] = na
        b['weight'] = EFFORT_WEIGHT.get(b['effort'], 2)
        if b['count'] > 0:
            b['score'] = b['count'] / float(b['weight'])
        if b['ev'] != 'n/a':
            cnt = 0
            for r in rejected:
                st, _smp2 = evidence_for(b['id'], feats[r['file']])
                if st == 'hit':
                    cnt += 1
            b['idiom_all'] = cnt
    ranked = [b for b in bmap.values() if b['count'] > 0]
    ranked.sort(key=lambda b: (-b['score'], -b['count'], b['id']))
    detector_ids = [bb['id'] for bb in bmap.values() if bb['ev'] != 'n/a']
    for b in ranked:
        co = []
        for other in detector_ids:
            if other == b['id']:
                continue
            cnt2 = 0
            for fn in b['files']:
                st2, _s3 = evidence_for(other, feats[fn])
                if st2 == 'hit':
                    cnt2 += 1
            if cnt2 > 0:
                co.append([other, cnt2])
        co.sort(key=lambda x: -x[1])
        b['cooccur'] = co[:8]
    acc = len(accepted)
    for b in ranked:
        acc += b['count']
        b['cum_accepted'] = acc
    ir_ok = sum(1 for r in accepted if r['ir_ok'])
    asm_ok = sum(1 for r in accepted if r['asm_ok'])
    report = dict(
        meta=dict(generated=time.strftime('%Y-%m-%dT%H:%M:%S'),
                  root=ROOT, git=git_info()[0], branch=git_info()[1],
                  stage0=os.path.abspath(stage0), stage0_sha=sha16_file(stage0),
                  pc=pc_meta.get('exe', ''), pc_src_sha=pc_meta.get('src_sha', ''),
                  pc_build_ms=pc_meta.get('build_ms', 0), pc_lines=pc_meta.get('lines', 0),
                  corpus=corpus, files=len(rows), limit=args.limit, jobs=args.jobs),
        totals=dict(files=len(rows), skip=len(skipped), accepted=len(accepted),
                    rejected=len(rejected), ir_identical=ir_ok, asm_identical=asm_ok),
        timing=dict(scan_wall_ms=scan_data.get('timing', {}).get('scan_wall_ms', 0),
                    stage0_sum_ms=scan_data.get('timing', {}).get('stage0_sum_ms', 0),
                    pa_sum_ms=scan_data.get('timing', {}).get('pa_sum_ms', 0),
                    pc_build_ms=pc_meta.get('build_ms', 0)),
        buckets=ranked,
        unmatched=bmap['B99']['files'],
        accepted_files=[r['file'] for r in accepted],
        risk=dict(accepted_ir_diff=[r['file'] for r in accepted if not r['ir_ok']],
                  ir_ok_asm_diff=[r['file'] for r in accepted if r['ir_ok'] and not r['asm_ok']]),
        skipped=[(r['file'], r['error']) for r in skipped],
        rows=rows)
    return report


def ev_text(b):
    tot = b['evidence_hit'] + b['evidence_miss']
    if tot == 0:
        return 'n/a'
    return str(b['evidence_hit']) + '/' + str(tot)


def print_console(report, args):
    t = report['totals']
    tm = report['timing']
    m = report['meta']
    say('')
    say('[result] files=%d accepted=%d (IR逐字节=%d asm逐字节=%d) rejected=%d stage0_skip=%d'
        % (t['files'], t['accepted'], t['ir_identical'], t['asm_identical'],
           t['rejected'], t['skip']))
    risk = report['risk']
    if risk['accepted_ir_diff']:
        names = risk['accepted_ir_diff']
        tail = '' if len(names) <= 8 else ' ...'
        say('[risk  ] accepted 但 IR 不逐字节（编译器正确性 bug 面）%d 例: %s%s'
            % (len(names), ', '.join(names[:8]), tail))
    if risk['ir_ok_asm_diff']:
        say('[risk  ] IR 逐字节但 asm 不逐字节（发射器 bug 面）%d 例: %s'
            % (len(risk['ir_ok_asm_diff']), ', '.join(risk['ir_ok_asm_diff'][:8])))
    n = max(t['files'], 1)
    say('[time  ] 全量扫描墙钟 %.2fs（stage0 ir 累计 %.1fs / pa_compiler 累计 %.1fs，平均 %.0f ms/例；pa_compiler 构建 %d ms）'
        % (tm['scan_wall_ms'] / 1000.0, tm['stage0_sum_ms'] / 1000.0,
           tm['pa_sum_ms'] / 1000.0, (tm['stage0_sum_ms'] + tm['pa_sum_ms']) / float(n),
           tm['pc_build_ms']))
    say('')
    say('[bucket] 非空桶 %d 个 + 未归因 %d 例；按 用例数/工作量(score) 排序，cum=乐观 accepted 上界（假设单门假说）：'
        % (len(report['buckets']), len(report['unmatched'])))
    say('%4s %6s %6s %8s %7s %6s  %s' % ('rank', 'count', 'cum', 'score', 'effort', 'ev', '桶'))
    for i, b in enumerate(report['buckets'], 1):
        say('%4d %6d %6d %8.1f %8s %6s  %s %s'
            % (i, b['count'], b['cum_accepted'], b['score'], b['effort'],
               ev_text(b), b['id'], b['title']))
    say('')
    show = report['buckets'][:12]
    if report['buckets']:
        say('[first5] score 前 5: ' + ', '.join(b['id'] + '(' + str(b['count']) + ')' for b in report['buckets'][:5]))
        b0 = report['buckets'][0]
        if b0.get('cooccur'):
            say('         ' + b0['id'] + ' 同文件还命中: ' + ', '.join(x[0] + '×' + str(x[1]) for x in b0['cooccur'][:6]))
    for i, b in enumerate(show, 1):
        say('  #%d %s %s（%d）' % (i, b['id'], b['title'], b['count']))
        say('     代表: ' + ', '.join(b['reps'][:10]) + ('' if len(b['files']) <= 10 else ' ...'))
    if len(report['buckets']) > 12:
        say('  ... 其余桶见 --md/--json 输出')
    if report['unmatched']:
        say('')
        say('[unmatched] 未归因 %d 例: %s' % (len(report['unmatched']), 
                                         ', '.join(report['unmatched'][:12])))
    if report['skipped']:
        say('[skip  ] stage0 ir 都拒绝（不计缺口，约去）%d 例: %s'
            % (len(report['skipped']), ', '.join(x[0] for x in report['skipped'][:8])))


def print_audit(report):
    say('')
    say('[audit] 机械归因核对：construct=首错构造在源文件中确有对应 AST 形态（强证据）；'
        'heuristic=形态启发（弱证据）；n/a=需类型推断/人工。')
    say('%4s %-42s %-10s %8s %8s %8s  %8s %8s'
        % ('id', '桶', '证据类', 'hit', 'miss', 'n/a', 'hit-rate', 'idiom_all'))
    strong_hit = strong_miss = 0
    for b in report['buckets']:
        tot = b['evidence_hit'] + b['evidence_miss']
        rate = ('%.0f%%' % (100.0 * b['evidence_hit'] / tot)) if tot else 'n/a'
        say('%4s %-42s %-10s %8d %8d %8d  %8s %8d'
            % (b['id'], b['title'][:42], b['ev'], b['evidence_hit'],
               b['evidence_miss'], b['evidence_na'], rate, b['idiom_all']))
        if b['ev'] == 'construct':
            strong_hit += b['evidence_hit']
            strong_miss += b['evidence_miss']
    tot = strong_hit + strong_miss
    if tot:
        say('[audit] construct 桶整体归因核对率: %d/%d = %.1f%%'
            % (strong_hit, tot, 100.0 * strong_hit / tot))


# ---------------------------------------------------------------- 输出
def write_tsv(report, path):
    out = ['file\tstatus\tbucket\tir_ok\tasm_ok\tst0_ms\tpa_ms\tfirst_error']
    for r in report['rows']:
        out.append('\t'.join([r['file'], r['status'], r.get('bucket', ''),
                               '1' if r['ir_ok'] else '0', '1' if r['asm_ok'] else '0',
                               str(r['st0_ms']), str(r['pa_ms']),
                               (r.get('detail') or r.get('error') or '').replace(chr(9), ' ')]))
    write_text(path, NL.join(out) + NL)


def write_json(report, path):
    data = dict(report)
    data.pop('rows', None)
    data['rows'] = report['rows']
    write_text(path, json.dumps(data, ensure_ascii=False, indent=1))


def write_md(report, path):
    L = []
    m = report['meta']
    t = report['totals']
    tm = report['timing']
    L.append('# R44 corpus1：tests/run canonical 缺口桶（自动生成）')
    L.append('')
    L.append('- 生成时间：' + m['generated'])
    L.append('- 仓库：' + m['root'] + ' @ ' + m['git'] + '（' + m['branch'] + '）')
    L.append('- stage0：' + m['stage0'] + '（sha16=' + m['stage0_sha'] + '）')
    L.append('- pa_compiler：' + str(m['pc']) + '（拼接 ' + str(m['pc_lines']) + ' 行，src_sha=' + str(m['pc_src_sha']) + '，构建 ' + str(m['pc_build_ms']) + ' ms）')
    L.append('- 语料：' + m['corpus'] + '（files=' + str(m['files']) + '，limit=' + str(m['limit']) + '，jobs=' + str(m['jobs']) + '）')
    L.append('')
    L.append('## 汇总')
    L.append('')
    L.append('| 指标 | 值 |')
    L.append('|---|---|')
    L.append('| files | %d |' % t['files'])
    L.append('| stage0_skip | %d（stage0 ir 都拒绝，不计缺口） |' % t['skip'])
    L.append('| accepted | %d |' % t['accepted'])
    L.append('| accepted IR 逐字节 | %d |' % t['ir_identical'])
    L.append('| accepted asm 逐字节 | %d |' % t['asm_identical'])
    L.append('| rejected（本报告分析对象） | %d |' % t['rejected'])
    L.append('| 全量扫描墙钟 | %.2f s（stage0 ir 累计 %.1f s / pa_compiler 累计 %.1f s，平均 %.0f ms/例） |'
             % (tm['scan_wall_ms'] / 1000.0, tm['stage0_sum_ms'] / 1000.0,
                tm['pa_sum_ms'] / 1000.0,
                (tm['stage0_sum_ms'] + tm['pa_sum_ms']) / float(max(t['files'], 1))))
    L.append('| pa_compiler 构建 | %d ms |' % tm['pc_build_ms'])
    L.append('')
    L.append('## 缺口桶表（按 用例数/工作量 排序）')
    L.append('')
    L.append('口径：`count`=首错归入该桶的 rejected 用例数；`cum`=按此顺序修完后 accepted 的**乐观上界**（假设每例只有一道门，实际会被后续门挡住，只用于排序比较）；`ev`=机械归因核对命中率（桶对应 AST 构造是否真出现在该文件）；`idiom_all`=该构造在**全部** rejected 文件中出现的次数（跨桶潜在影响面）。')
    L.append('')
    L.append('| rank | 桶 | 需要补的 selfhost 能力（一句话） | count | cum | effort | score | ev | idiom_all |')
    L.append('|---|---|---|---|---|---|---|---|---|')
    for i, b in enumerate(report['buckets'], 1):
        L.append('| %d | %s %s | %s | %d | %d | %s | %.1f | %s | %d |'
                 % (i, b['id'], b['title'], b['cap'], b['count'], b['cum_accepted'],
                    b['effort'], b['score'], ev_text(b), b['idiom_all']))
    L.append('')
    L.append('## 每桶明细与代表用例（前 10）')
    L.append('')
    for b in report['buckets']:
        L.append('### ' + b['id'] + ' ' + b['title'] + '（count=' + str(b['count']) + '，' + b['effort'] + '）')
        L.append('')
        L.append('- 需要补：' + b['cap'])
        L.append('- 参考用例/形态：' + b['ref'])
        L.append('- 代表用例：' + ', '.join(b['reps'][:10]) + ('' if len(b['files']) <= 10 else ' ...（共 %d 例）' % len(b['files'])))
        if b.get('cooccur'):
            L.append('- 同文件还命中（跨桶掩蔽）：' + ', '.join(x[0] + '×' + str(x[1]) for x in b['cooccur']))
        L.append('')
    if report['unmatched']:
        L.append('## 未归因（需补规则/人工）')
        L.append('')
        for fn in report['unmatched']:
            row = [r for r in report['rows'] if r['file'] == fn][0]
            L.append('- ' + fn + ' :: ' + str(row.get('detail', '')))
        L.append('')
    risk = report['risk']
    L.append('## accepted 正确性风险（不是缺口，是 bug 面）')
    L.append('')
    L.append('- accepted 但 IR 不逐字节：' + (', '.join(risk['accepted_ir_diff']) or '无'))
    L.append('- IR 逐字节但 asm 不逐字节：' + (', '.join(risk['ir_ok_asm_diff']) or '无'))
    L.append('')
    if report['skipped']:
        L.append('## stage0_skip（stage0 ir 都拒绝，不在口径内）')
        L.append('')
        for fn, err in report['skipped']:
            L.append('- ' + fn + ' :: ' + err)
        L.append('')
    L.append('## 方法与口径')
    L.append('')
    L.append('- 判定与 tools/selfhost_asm_diff.sh --corpus 同口径：固定 -O0 简化开关；stage0 `ir -O0` 预筛；pa_compiler `--mode=canonical`；IR/asm 逐字节比较。')
    L.append('- 首错 = pa_compiler stderr 第一条非空行，去掉 `pa_compiler: ` / `pa_compiler: unsupported: ` 前缀。')
    L.append('- 桶规则见 tools/selfhost_corpus_gaps.py 的 RULE_ORDER（顺序敏感，首个命中）；数字规范化为 N 后匹配。')
    L.append('- effort 是相对权重（S=1/M=2/L=4/XL=8），不是精确工时；score = count / effort。')
    write_text(path, NL.join(L) + NL)


# ---------------------------------------------------------------- 单文件归因
def explain_file(args, pc):
    path = os.path.abspath(args.explain)
    if not os.path.isfile(path):
        sys.stderr.write('no such file: ' + path + NL)
        return 2
    feats = ast_features(path)
    say('[explain] ' + path)
    ref = os.path.join(args.work, 'explain.ref.ir')
    rc, _out, err, ms = run_cmd([args.stage0, 'ir', '-O0', path], timeout=180,
                                stdout_path=ref)
    if rc != 0:
        say('  stage0 ir 拒绝（stage0_skip）：' + first_line(err))
        return 0
    out_s = os.path.join(args.work, 'explain.s')
    rc2, _out2, err2, ms2 = run_cmd([pc, path, out_s, '--mode=canonical'], timeout=180)
    if rc2 == 0:
        say('  accepted（canonical 退出 0）')
        return 0
    first = first_line(err2)
    bucket, detail = classify_detail(first, feats)
    spec = [b for b in BUCKETS if b['id'] == bucket][0]
    say('  首错: ' + first)
    say('  归桶: ' + bucket + ' ' + spec['title'] + '（effort=' + spec['effort'] + '）')
    say('  需要补: ' + spec['cap'])
    st, smp = evidence_for(bucket, feats)
    say('  归因核对: ' + st + ('' if not smp else ' :: ' + smp))
    say('  候选行（按桶 hints 子串）:')
    lines = read_text(path).split(NL)
    shown = 0
    for i, ln in enumerate(lines, 1):
        hit = False
        for sub in spec['hints']:
            if sub in ln:
                hit = True
                break
        if hit:
            say('    %4d: %s' % (i, ln.strip()[:100]))
            shown += 1
            if shown >= 8:
                break
    if shown == 0:
        say('    （无）')
    return 0


# ---------------------------------------------------------------- 最小 repro
REPROS = [
    ['B01', 'unannotated_param', ['def f(x):', '    return x', 'print(f(1))']],
    ['B02', 'object_annotation', ['def f(x: object) -> None:', '    print(0)']],
    ['B03', 'from_import', ['from os.path import join', 'print(1)']],
    ['B04', 'import_module', ['import os', 'print(1)']],
    ['B05', 'class_inheritance', ['class A:', '    x: int', 'class B(A):', '    y: int',
                                  'a = A()', 'b = B()', 'print(b.y)']],
    ['B06', 'field_default', ['class A:', '    x: int = 1', 'a = A()', 'print(a.x)']],
    ['B07', 'async_function', ['async def f() -> None:', '    print(1)']],
    ['B08', 'yield_expr', ['def g() -> int:', '    yield 1', 'print(0)']],
    ['B09', 'nested_function', ['def outer() -> int:', '    def inner() -> int:',
                                '        return 1', '    return inner()', 'print(outer())']],
    ['B10', 'list_comprehension', ['xs: list[int] = [1, 2]',
                                   'ys: list[int] = [x + 1 for x in xs]', 'print(ys[0])']],
    ['B11', 'fstring_conversion', ['n: int = 1', 's: str = f\'prefix {n!r}\'', 'print(s)']],
    ['B12', 'default_param', ['def f(x: int = 3) -> int:', '    return x', 'print(f())']],
    ['B13', 'range_value', ['r = range(5)', 'print(len(r))']],
    ['B14', 'str_rsplit', ['s: str = \'a,b\'', 'parts: list[str] = s.rsplit(\',\', 1)',
                         'print(parts[0])']],
    ['B15', 'dict_float_value', ['d: dict[str, float] = {\'a\': 1.5}', 'print(0)']],
    ['B16', 'for_hetero_tuple', ['t: tuple[int, str] = (1, \'a\')', 'for x in t:',
                                  '    print(x)']],
    ['B17', 'print_list', ['xs: list[int] = [1, 2]', 'print(xs)']],
    ['B18', 'str_mul_int', ['s: str = \'a\' * 3', 'print(s)']],
    ['B20', 'implicit_field_none', ['class A:', '    def __init__(self) -> None:',
                                    '        self.n = None', 'a = A()', 'print(0)']],
    ['B21', 'cimport', ['cimport cstdio', 'print(0)']],
    ['B22', 'del_stmt', ['xs: list[int] = [1, 2]', 'del xs[0]', 'print(len(xs))']],
    ['B22', 'slice_assign', ['xs: list[int] = [1, 2, 3]', 'xs[1:] = [9]', 'print(len(xs))']],
    ['B23', 'finally_return', ['def f() -> int:', '    try:', '        return 1',
                              '    finally:', '        print(2)', 'print(f())']],
    ['B24', 'tuple_unpack_assign', ['a, b = 1, 2', 'print(a, b)']],
]


def run_repros(pc, args):
    outdir = args.repro_out or os.path.join(args.work, 'repro')
    os.makedirs(outdir, exist_ok=True)
    rows = []
    for item in REPROS:
        bid, name, src_lines = item
        src = os.path.join(outdir, bid + '_' + name + '.py')
        write_text(src, NL.join(src_lines) + NL)
        out = os.path.join(outdir, bid + '_' + name + '.s')
        rc, _o, err, ms = run_cmd([pc, src, out, '--mode=canonical'], timeout=120)
        if rc == 0:
            got = 'ACCEPT'
            detail = ''
        else:
            first = first_line(err)
            feats = ast_features(src)
            detail = strip_pc_prefix(first)
            got, _d = classify_detail(first, feats)
        rows.append(dict(bucket=bid, name=name, expect=bid, got=got,
                         ok=(got == bid), error=detail[:100], src=src, ms=ms))
    okn = sum(1 for r in rows if r['ok'])
    say('')
    say('[repro] ' + str(len(rows)) + ' 只最小 repro，归因命中 ' + str(okn) + '/' + str(len(rows)))
    say('%5s %-26s %-6s %-6s %-4s %s' % ('桶', 'repro', '期望', '实际', 'OK', '首错'))
    for r in rows:
        say('%5s %-26s %-6s %-6s %-4s %s'
            % (r['bucket'], r['name'], r['expect'], r['got'],
               'OK' if r['ok'] else 'FAIL', r['error']))
    write_text(os.path.join(outdir, 'repro.json'),
               json.dumps(rows, ensure_ascii=False, indent=1))
    L = ['# 每桶最小 repro（R44 corpus1，自动验证）', '']
    L.append('验证方式：写 <桶id>_<name>.py 后跑 pa_compiler canonical，首错按同一套桶规则归类，须等于期望桶。')
    L.append('')
    L.append('| 桶 | repro 文件 | 期望 | 实际 | OK | 首错 |')
    L.append('|---|---|---|---|---|---|')
    for r in rows:
        L.append('| %s | %s | %s | %s | %s | %s |'
                 % (r['bucket'], os.path.basename(r['src']), r['expect'], r['got'],
                    'OK' if r['ok'] else 'FAIL', r['error']))
    write_text(os.path.join(outdir, 'repro.md'), NL.join(L) + NL)
    return 0 if okn == len(rows) else 1


# ---------------------------------------------------------------- R61 qdebt：accepted 但 IR 不逐字节
# 只读报告：对「canonical 接受、但与 stage0 `ir -O0` 不逐字节」的用例逐例汇总差异形态
# （hunk 数 / 增删行 / 首个 hunk / 形态计数），供 docs/arch/138-r61-qdebt-attribution.md
# 的逐例归因复现。依赖一次全量扫描留在 work/out 下的 <name>.ref.ir 与 <name>.s.ir
# （--rescan 后即存在；--classify-only 复用缓存时要求这两个文件仍在）。
QDEBT_TOKEN_RE = re.compile(r'(%\d+|#\d+|s\d+|g\d+|f\d+)')
QDEBT_TYPE_RE = re.compile(r'  ; .*$')


def qdebt_norm_numbers(text):
    # 只规范化「引用编号」（vreg/字符串池/槽/全局/函数下标），保留字面量数值：
    # `const.int 3` vs `const.int 1` 是语义差，不能被编号归一吞掉。
    return QDEBT_TOKEN_RE.sub('N', text)


def qdebt_strip_type(text):
    return QDEBT_TYPE_RE.sub('', text)


def qdebt_pair_kind(a, b):
    if a == b:
        return 'equal'
    if qdebt_strip_type(a) == qdebt_strip_type(b):
        return 'type'
    if qdebt_norm_numbers(a) == qdebt_norm_numbers(b):
        return 'number'
    ra = re.sub(r'pa_rc_[a-z_]+', 'RC', a)
    rb = re.sub(r'pa_rc_[a-z_]+', 'RC', b)
    if qdebt_norm_numbers(ra) == qdebt_norm_numbers(rb):
        return 'rc'
    return 'structural'


def qdebt_ir_diff(ref_path, mine_path):
    # 逐例 IR 文本差：hunk 数、增删行、首个 hunk 原文、形态计数。
    import difflib
    ref = read_text(ref_path).split(NL)
    mine = read_text(mine_path).split(NL)
    sm = difflib.SequenceMatcher(None, ref, mine)
    cats = {}
    hunks = []
    nadd = 0
    ndel = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal':
            continue
        hunks.append(dict(tag=tag, ref_first=i1 + 1, mine_first=j1 + 1,
                          ref_count=i2 - i1, mine_count=j2 - j1,
                          ref_lines=ref[i1:i2][:8], mine_lines=mine[j1:j2][:8]))
        if tag == 'replace':
            ndel += i2 - i1
            nadd += j2 - j1
            n = max(i2 - i1, j2 - j1)
            k = 0
            while k < n:
                a = ref[i1 + k] if i1 + k < i2 else ''
                b = mine[j1 + k] if j1 + k < j2 else ''
                c = qdebt_pair_kind(a, b) if a and b else ('del' if a else 'add')
                cats[c] = cats.get(c, 0) + 1
                k += 1
        elif tag == 'delete':
            ndel += i2 - i1
            for a in ref[i1:i2]:
                c = 'rc-del' if 'pa_rc_' in a else 'del'
                cats[c] = cats.get(c, 0) + 1
        else:
            nadd += j2 - j1
            for b in mine[j1:j2]:
                c = 'rc-add' if 'pa_rc_' in b else 'add'
                cats[c] = cats.get(c, 0) + 1
    return dict(hunks=len(hunks), add=nadd, delete=ndel, cats=cats,
                first=(hunks[0] if hunks else None))


def qdebt_first_snippet(item):
    # 首个 hunk 的「首条 ref 行 → 首条 mine 行」摘要（无则退化为增/删行）。
    f = item.get('first')
    if not f:
        return ''
    a = f['ref_lines'][0].strip() if f['ref_lines'] else '(inserted)'
    b = f['mine_lines'][0].strip() if f['mine_lines'] else '(deleted)'
    if len(a) > 88:
        a = a[:85] + '...'
    if len(b) > 88:
        b = b[:85] + '...'
    return 'ref: ' + a + ' ⟶ mine: ' + b


def run_qdebt(args):
    # 入口：复用最近一次全量扫描（scan.json + work/out/*.ref.ir/*.s.ir）。
    work = args.work
    cache = os.path.join(work, 'scan.json')
    outdir = os.path.join(work, 'out')
    if not os.path.isfile(cache):
        sys.stderr.write('没有扫描缓存（先跑一次全量扫描）: ' + cache + NL)
        return 2
    scan = json.loads(read_text(cache))
    rows = scan.get('rows', [])
    if not rows:
        sys.stderr.write('扫描缓存没有 rows: ' + cache + NL)
        return 2
    targets = [r for r in rows if r.get('status') == 'accepted' and not r.get('ir_ok')]
    targets.sort(key=lambda r: r['file'])
    miss = []
    details = []
    for r in targets:
        name = r['file']
        ref_ir = os.path.join(outdir, name + '.ref.ir')
        mine_ir = os.path.join(outdir, name + '.s.ir')
        if not (os.path.isfile(ref_ir) and os.path.isfile(mine_ir)):
            miss.append(name)
            continue
        d = qdebt_ir_diff(ref_ir, mine_ir)
        d['file'] = name
        details.append(d)
    if miss:
        sys.stderr.write('缺中间 IR（重跑全量扫描后重试）: ' + ', '.join(miss) + NL)
        return 2
    accepted = sum(1 for r in rows if r.get('status') == 'accepted')
    ir_ok = sum(1 for r in rows if r.get('status') == 'accepted' and r.get('ir_ok'))
    say('[qdebt] accepted=' + str(accepted) + ' ir_identical=' + str(ir_ok) +
        ' ir_diff=' + str(len(details)))
    say('%5s %-34s %5s %9s %8s  %s' % ('#', 'file', 'hunks', '+/-', 'cats', '首个 hunk 摘要'))
    i = 0
    for d in details:
        i += 1
        cats = ','.join(k + '=' + str(v) for k, v in sorted(d['cats'].items(), key=lambda kv: -kv[1]))
        say('%5d %-34s %5d %9s %8s  %s' % (i, d['file'], d['hunks'],
                                            '+' + str(d['add']) + '/-' + str(d['delete']),
                                            '', qdebt_first_snippet(d)))
        say('      cats: ' + cats)
    if args.qdebt_json:
        write_text(args.qdebt_json, json.dumps(dict(accepted=accepted, ir_identical=ir_ok,
                                                ir_diff=len(details), cases=details),
                                                ensure_ascii=False, indent=1))
        say('[out   ] qdebt json -> ' + args.qdebt_json)
    if args.qdebt_md:
        L = ['# R61 qdebt：accepted 但 IR 不逐字节（自动生成）', '']
        L.append('- 生成时间：' + time.strftime('%Y-%m-%dT%H:%M:%S'))
        L.append('- work：' + work + '（scan.json + out/*.ref.ir/*.s.ir）')
        L.append('- accepted=' + str(accepted) + '，IR 逐字节=' + str(ir_ok) +
                 '，IR 不逐字节=' + str(len(details)))
        L.append('')
        L.append('| # | file | hunks | +add/-del | 首个 hunk（ref 行号 / mine 行号） | 首差摘要 | 形态计数 |')
        L.append('|---|---|---|---|---|---|---|')
        i = 0
        for d in details:
            i += 1
            f = d.get('first') or {}
            where = str(f.get('ref_first', '?')) + ' / ' + str(f.get('mine_first', '?'))
            cats = ', '.join(k + '=' + str(v) for k, v in sorted(d['cats'].items(), key=lambda kv: -kv[1]))
            snip = qdebt_first_snippet(d).replace('|', '\\|')
            L.append('| %d | %s | %d | +%d/-%d | %s | %s | %s |'
                     % (i, d['file'], d['hunks'], d['add'], d['delete'], where, snip, cats))
        L.append('')
        L.append('口径：canonical 接受后，与 stage0 `ir -O0` 逐字节比较；形态计数按 hunk 内')
        L.append('replace/insert/delete 行对归类（type=仅类型注释差 / number=仅引用编号差 /')
        L.append('rc=仅 pa_rc_* 名差 / structural=指令或操作数语义差 / rc-add|del=rc 行增删 / add|del=其他增删）。')
        write_text(args.qdebt_md, NL.join(L) + NL)
        say('[out   ] qdebt md -> ' + args.qdebt_md)
    return 0


# ---------------------------------------------------------------- main
def main(argv):
    ap = argparse.ArgumentParser(
        description='R44 corpus1: tests/run canonical 缺口桶 / 优先级 / 最小 repro')
    ap.add_argument('--stage0', default=DEFAULT_STAGE0, help='stage0 编译器路径（默认 build/lead/pyadamas）')
    ap.add_argument('--corpus', default=DEFAULT_CORPUS, help='逐文件扫描的语料目录（默认 tests/run）')
    ap.add_argument('--pa-compiler', default='', help='复用既有 pa_compiler 产物，跳过拼接构建')
    ap.add_argument('--work', default=DEFAULT_WORK, help='缓存/产物目录（默认 build/r44-corpus-gaps）')
    ap.add_argument('--jobs', type=int, default=min(8, os.cpu_count() or 4))
    ap.add_argument('--limit', type=int, default=0, help='只扫前 N 个文件（冒烟；默认 0=全量）')
    ap.add_argument('--rebuild', action='store_true', help='强制重建 pa_compiler')
    ap.add_argument('--rescan', action='store_true', help='忽略扫描缓存重新扫描')
    ap.add_argument('--classify-only', action='store_true', help='复用 work/scan.json，只重跑桶规则/报告')
    ap.add_argument('--json', default='', help='报告 JSON 输出路径')
    ap.add_argument('--tsv', default='', help='逐文件 TSV 输出路径')
    ap.add_argument('--md', default='', help='报告 Markdown 输出路径')
    ap.add_argument('--reps', type=int, default=10, help='每桶代表用例数（默认 10）')
    ap.add_argument('--audit', action='store_true', help='打印机械归因核对表')
    ap.add_argument('--explain', default='', help='单文件：打印首错/归桶/证据/候选行')
    ap.add_argument('--repro', action='store_true', help='生成并验证每桶最小 repro')
    ap.add_argument('--repro-out', default='', help='repro 输出目录（默认 work/repro）')
    ap.add_argument('--qdebt', action='store_true',
                    help='R61：只读报告 accepted 但 IR 不逐字节的用例（复用 scan.json + work/out）')
    ap.add_argument('--qdebt-json', default='', help='qdebt 报告 JSON 输出路径')
    ap.add_argument('--qdebt-md', default='', help='qdebt 报告 Markdown 输出路径')
    args = ap.parse_args(argv)
    args.stage0 = os.path.abspath(args.stage0)
    args.corpus = os.path.abspath(args.corpus)
    args.work = os.path.abspath(args.work)
    if args.qdebt:
        # R61 只读报告：复用最近一次全量扫描，不要求 stage0/语料仍在场。
        return run_qdebt(args)
    if not os.path.isfile(args.stage0):
        sys.stderr.write('stage0 不存在: ' + args.stage0 + NL)
        return 2
    if not os.path.isdir(args.corpus):
        sys.stderr.write('corpus 目录不存在: ' + args.corpus + NL)
        return 2
    os.makedirs(args.work, exist_ok=True)
    if args.explain:
        pc = args.pa_compiler or build_pa_compiler(args.stage0, args.work, args.rebuild)[0]
        return explain_file(args, pc)
    if args.repro:
        pc = args.pa_compiler or build_pa_compiler(args.stage0, args.work, args.rebuild)[0]
        return run_repros(pc, args)
    if args.classify_only:
        cache = os.path.join(args.work, 'scan.json')
        if not os.path.isfile(cache):
            sys.stderr.write('没有扫描缓存（先跑一次全量）: ' + cache + NL)
            return 2
        scan = json.loads(read_text(cache))
        pc_meta = {}
        say('[scan  ] --classify-only 复用 ' + cache + '（files=' + str(len(scan.get('rows', []))) + '）')
    else:
        if args.pa_compiler:
            pc = os.path.abspath(args.pa_compiler)
            if not os.path.isfile(pc):
                sys.stderr.write('pa_compiler 不存在: ' + pc + NL)
                return 2
            pc_meta = dict(exe=pc, src_sha=sha16_file(pc), build_ms=0, lines=0)
            say('[build ] 复用外部 pa_compiler: ' + pc)
        else:
            pc, pc_meta = build_pa_compiler(args.stage0, args.work, args.rebuild)
        scan = scan_corpus(args.corpus, args.stage0, pc, args.work, args.jobs,
                           args.limit, args.rescan, pc_meta)
    report = build_report(scan, args.corpus, args, pc_meta, args.stage0)
    print_console(report, args)
    if args.audit:
        print_audit(report)
    if args.md:
        write_md(report, args.md)
        say('[out   ] md  -> ' + args.md)
    if args.json:
        write_json(report, args.json)
        say('[out   ] json -> ' + args.json)
    if args.tsv:
        write_tsv(report, args.tsv)
        say('[out   ] tsv -> ' + args.tsv)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
