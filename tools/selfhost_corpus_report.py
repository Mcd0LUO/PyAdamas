#!/usr/bin/env python3
# tools/selfhost_corpus_report.py —— 真语料 canonical 接受/拒绝归类报告（R33/frontsem）
#
# 用途：对 --corpus 口径（默认 tests/run）逐个源文件跑 canonical 全链，统计：
#   accepted / ir_identical / asm_identical，以及被 --corpus 扫描吞掉的拒绝原因分组。
# 与 tools/selfhost_asm_diff.sh --corpus 的判定完全同口径（stage0 ir 先筛，再 pa_compiler）；
# 额外打印每个拒绝用例的第一行 stderr + 全组文件清单，用于选下一批前端语义墙。
#
# 用法：python3 tools/selfhost_corpus_report.py [pyadamas] [case_dir] [--all] [--files]
#   --all    连 stage0 也拒绝的用例一起列（默认只列 stage0 可 ir 的）
#   --files  打印每个用例的明细行
import os
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 与 tools/selfhost_asm_diff.sh 的 -O0 简化开关同口径（否则 stage0 ir 形态不同，
# 会造成 IR 比较假阴性）。
ENV = dict(os.environ)
ENV.update({
    'PYADAMAS_NO_RA': '1', 'PYADAMAS_FWD_TEMP': '0', 'PYADAMAS_SLOT_FWD': '0',
    'PYADAMAS_FWD_GLOBAL': '0', 'PYADAMAS_CALL_LEA': '0', 'PYADAMAS_INT_TESTFUSE': '0',
    'PYADAMAS_STG_FWD': '0', 'PYADAMAS_LEN_CMP': '0', 'PYADAMAS_IDX_FAST': '0',
    'PYADAMAS_RA_SLOTALIAS': '0',
})


def build_compiler(stage0, tmp):
    src = os.path.join(tmp, 'pa_compiler_src.py')
    parts = []
    # R39 拆分后的显式拼接顺序（禁止 glob）：
    # parser.py -> asm_parse -> asm_analysis -> asm_emit -> asm.py -> lower_base
    # -> lower_expr -> lower_stmt -> pa_compiler.py；parser/asm 去掉尾部 def main()。
    order = ('parser.py', 'asm_parse.py', 'asm_analysis.py', 'asm_emit.py', 'asm.py',
             'lower_base.py', 'lower_expr.py', 'lower_stmt.py', 'pa_compiler.py')
    for name in order:
        with open(os.path.join(ROOT, 'selfhost', name), 'r') as f:
            text = f.read()
        if name in ('parser.py', 'asm.py'):
            out = []
            for line in text.split('\n'):
                if line == 'def main() -> int:':
                    break
                out.append(line)
            parts.append('\n'.join(out))
        else:
            parts.append(text)
    with open(src, 'w') as f:
        f.write('\n'.join(parts))
    exe = os.path.join(tmp, 'pa_compiler')
    r = subprocess.run([stage0, 'build', '-O1', '-o', exe, src], capture_output=True, text=True, env=ENV, errors='replace')
    if r.returncode != 0:
        sys.stderr.write('build pa_compiler failed:\n' + r.stderr[:2000]); sys.exit(1)
    return exe


def group_key(msg):
    m = msg.strip()
    for pref in ('lower unsupported: ', 'pa_compiler: lower unsupported: '):
        if m.startswith(pref):
            m = m[len(pref):]
    # 归并到语义墙：取消息里的关键字做粗分类，保留细节供人工看
    rules = [
        ('导入/import', ('import',)),
        ('类/class', ('class ', 'class', 'method', 'attribute', 'self')),
        ('float', ('float', 'Float', 'f64', 'xmm')),
        ('None 注解', ('None', 'none')),
        ('间接调用', ('indirect', 'call.', 'callable', 'callee', 'func value', 'Call')),
        ('async/await', ('async', 'await', 'Await')),
        ('异常/try', ('try', 'except', 'raise', 'Try')),
        ('生成器/yield', ('yield', 'generator', 'Yield')),
        ('容器/dict/tuple', ('dict', 'tuple', 'set ', 'list[', 'str[', 'subscript', 'Subscript')),
        ('str/转换', ('str(', 'str', 'convert', 'Convert', 'f-string', 'format')),
        ('其它注解', ('annotation', 'ann', 'Annotated')),
    ]
    for label, keys in rules:
        for k in keys:
            if k in m:
                return label + ' :: ' + m
    return '其它 :: ' + m


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    flags = [a for a in sys.argv[1:] if a.startswith('--')]
    stage0 = args[0] if args else os.path.join(ROOT, 'build', 'lead', 'pyadamas')
    case_dir = args[1] if len(args) > 1 else os.path.join(ROOT, 'tests', 'run')
    show_all = '--all' in flags
    show_files = '--files' in flags
    if not os.path.isdir(case_dir):
        sys.stderr.write('no such case dir: ' + case_dir + '\n'); sys.exit(2)
    # 源码路径统一转绝对：stage0 ir 的 __file__ 是绝对路径，而 pa_compiler 的下游
    # 直接用传入 srcpath；相对路径会造成 IR 假 diff（harness 本身也传绝对路径）。
    case_dir = os.path.abspath(case_dir)
    tmp = tempfile.mkdtemp(prefix='selfhost-corpus-')
    exe = build_compiler(stage0, tmp)
    files = sorted(f for f in os.listdir(case_dir) if f.endswith('.py'))
    total = skip = accepted = nir = nasm = 0
    groups = defaultdict(list)
    details = []
    for name in files:
        total += 1
        src = os.path.join(case_dir, name)
        irf = os.path.join(tmp, 'c.ir')
        with open(irf, 'w') as f:
            r = subprocess.run([stage0, 'ir', '-O0', src], stdout=f, stderr=subprocess.DEVNULL, env=ENV)
        if r.returncode != 0:
            skip += 1
            continue
        outf = os.path.join(tmp, 'c.s')
        r = subprocess.run([exe, src, outf, '--mode=canonical'], capture_output=True, text=True, env=ENV, errors='replace')
        if r.returncode != 0:
            lines = [ln for ln in r.stderr.split('\n') if ln.strip()]
            msg = lines[0] if lines else '(no stderr)'
            groups[group_key(msg)].append(name)
            if show_files:
                details.append('REJECT ' + name + ' :: ' + msg)
            continue
        accepted += 1
        same_ir = os.path.exists(outf + '.ir') and open(outf + '.ir', 'rb').read() == open(irf, 'rb').read()
        same_asm = False
        if same_ir:
            nir += 1
            ref = subprocess.run([stage0, 'asm', '-O0', src], capture_output=True, text=True, env=ENV, errors='replace')
            if ref.returncode == 0 and ref.stdout == open(outf, 'r').read():
                nasm += 1
                same_asm = True
        details.append('ACCEPT ' + name + (' IR+ASM' if same_asm else (' IR only' if same_ir else ' IR-DIFF')))
    print('corpus: files=%d stage0_skip=%d accepted=%d ir_identical=%d asm_identical=%d rejected=%d'
          % (total, skip, accepted, nir, nasm, total - skip - accepted))
    print()
    print('reject groups (first stderr line, by wall): %d groups, %d files' % (len(groups), sum(len(v) for v in groups.values())))
    for key in sorted(groups, key=lambda k: -len(groups[k])):
        print('%4d  %s' % (len(groups[key]), key))
        if show_files:
            print('      ' + '\n      '.join(groups[key]))
    if show_all or show_files:
        print()
        print('details (accepted only shown with --files):')
        for d in details:
            print('  ' + d)


if __name__ == '__main__':
    main()
