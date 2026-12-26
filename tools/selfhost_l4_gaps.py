#!/usr/bin/env python3
'''tools/selfhost_l4_gaps.py -- L4 typecheck layer gap list (frontend + typecheck -> pa_compiler).

Read-only on selfhost/*.py; all outputs go to the work directory. Three parts:
  1. Construct inventory: annotation shapes / statements / expressions / builtin calls / host
     methods in typecheck.py, compared with L1-L3 (lexer+parser+desugar), marking
     typecheck-only constructs, frequency, first line.
  2. Minimal repro matrix: one reference-compiler-valid tiny case per construct class; for
     each case run reference-compiler build / ir -O0 (recording expected IR form) +
     pa_compiler canonical/native, recording acceptance and first error.
  3. Gap verdict: cases rejected by canonical are gap items; combined with the actual L4
     canonical first error, output the "what L4 still needs to be accepted by pa compiler" list.

Usage:
  python3 tools/selfhost_l4_gaps.py [--stage0 PATH] [--pa-compiler PATH]
                                    [--work DIR] [--json FILE]

Exit code: 0 = completed; 2 = environment problem (missing reference compiler / pa_compiler build failed).
'''
import argparse
import ast
import collections
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "src")
TOOLS = os.path.join(ROOT, 'tools')
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import selfhost_manifest as MF  # noqa: E402
# typecheck/parser/desugar are split into shards; static census uses the reconstructed original files (line numbers = original line numbers).
ANALYSIS_DIR = SELFHOST
PC_PREFIX = 'pa_compiler: '
NL = chr(10)
HEAD = 'import sys' + NL

FRONTEND_FILES = ['lexer.py', 'parser.py', 'desugar.py']
TYPECHECK_FILE = 'typecheck.py'

SCALARS = ('int', 'str', 'bool', 'float', 'None', 'bytes', 'u64', 'big')
BUILTINS = [
    'len', 'range', 'str', 'int', 'float', 'bool', 'ord', 'chr', 'print', 'open',
    'format', 'isinstance', 'bytes', 'sorted', 'min', 'max', 'abs', 'id', 'type',
    'repr', 'sum', 'enumerate', 'zip', 'list', 'dict', 'set', 'tuple', 'callable',
    'hasattr', 'getattr', 'setattr', 'hash', 'iter', 'next', 'reversed', 'any',
    'all', 'round', 'divmod', 'pow', 'hex', 'oct', 'bin', 'cast_u64', 'cast_i64',
]
HOST_METHODS = [
    'append', 'pop', 'insert', 'extend', 'join', 'split', 'startswith', 'endswith',
    'strip', 'lstrip', 'rstrip', 'find', 'rfind', 'replace', 'lower', 'upper',
    'encode', 'decode', 'read', 'readline', 'readlines', 'close', 'write', 'flush',
    'format', 'keys', 'values', 'items', 'get', 'setdefault', 'update', 'copy',
    'clear', 'index', 'count', 'remove', 'sort', 'reverse', 'isdigit', 'isalpha',
]


def read(path):
    with open(path, 'r', encoding='utf-8', errors='surrogateescape') as f:
        return f.read()


def write(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, 'w', encoding='utf-8', errors='surrogateescape') as f:
        f.write(text)


def run(cmd, timeout=300):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, b'', b'timeout'
    except FileNotFoundError as e:
        return 127, b'', str(e).encode('utf-8', 'replace')


def dec(data):
    return data.decode('utf-8', 'replace')


def first_err(stderr):
    for ln in dec(stderr).splitlines():
        s = ln.strip()
        if not s or s.startswith('stats '):
            continue
        if s.startswith(PC_PREFIX):
            s = s[len(PC_PREFIX):]
        return s
    return ''


def split_top(s):
    out = []
    depth = 0
    cur = []
    for c in s:
        if c in '[(':
            depth += 1
        elif c in '])':
            depth -= 1
        if c == ',' and depth == 0:
            out.append(''.join(cur))
            cur = []
        else:
            cur.append(c)
    if cur:
        out.append(''.join(cur))
    return out


def ann_shape(txt):
    s = txt.strip()
    if s in SCALARS:
        return s
    if s.startswith('list[') and s.endswith(']'):
        return 'list[' + ann_shape(s[5:-1]) + ']'
    if s.startswith('dict[') and s.endswith(']'):
        parts = split_top(s[5:-1])
        if len(parts) == 2:
            return 'dict[' + ann_shape(parts[0]) + ',' + ann_shape(parts[1]) + ']'
        return 'dict'
    if s.startswith('tuple['):
        return 'tuple'
    if s.startswith('set['):
        return 'set'
    if s.startswith('Optional[') or s.startswith('Union['):
        return 'union'
    if s == '':
        return 'empty'
    c = s[0]
    if c.isupper() or (c.isalpha() and s.replace('_', '').replace('.', '').isalnum()):
        return 'class'
    return 'other:' + s


class Inv:
    def __init__(self):
        self.c = collections.Counter()
        self.first = {}

    def bump(self, key, lineno):
        self.c[key] += 1
        ln = lineno or 0
        if ln and (key not in self.first or ln < self.first[key]):
            self.first[key] = ln


def inventory(path):
    tree = ast.parse(read(path))
    inv = Inv()
    classes = [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]
    ann_fields = {}
    for cd in classes:
        names = set()
        for b in cd.body:
            if isinstance(b, ast.AnnAssign) and isinstance(b.target, ast.Name):
                names.add(b.target.id)
        ann_fields[cd.name] = names
    for cd in classes:
        for b in cd.body:
            if isinstance(b, ast.AnnAssign) and b.value is None:
                inv.bump('field:' + ann_shape(ast.unparse(b.annotation)), b.lineno)
        for fn in cd.body:
            if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for st in ast.walk(fn):
                if not isinstance(st, ast.Assign):
                    continue
                for tg in st.targets:
                    if not isinstance(tg, ast.Attribute):
                        continue
                    if not (isinstance(tg.value, ast.Name) and tg.value.id == 'self'):
                        continue
                    if tg.attr in ann_fields.get(cd.name, set()):
                        continue
                    kind = 'other'
                    if isinstance(st.value, ast.List):
                        kind = 'emptylist' if not st.value.elts else 'list'
                    elif isinstance(st.value, ast.Constant) and st.value.value is None:
                        kind = 'none'
                    inv.bump('field-implicit:' + kind, st.lineno)
    for n in ast.walk(tree):
        if isinstance(n, ast.AnnAssign):
            if n.value is not None:
                inv.bump('var:' + ann_shape(ast.unparse(n.annotation)), n.lineno)
            elif not isinstance(n.target, ast.Name):
                inv.bump('var:' + ann_shape(ast.unparse(n.annotation)), n.lineno)
        if isinstance(n, ast.arg) and n.annotation is not None:
            inv.bump('arg:' + ann_shape(ast.unparse(n.annotation)), n.lineno)
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.returns is not None:
            inv.bump('ret:' + ann_shape(ast.unparse(n.returns)), n.lineno)
        if isinstance(n, ast.Try):
            inv.bump('stmt:Try', n.lineno)
            for h in n.handlers:
                if h.name:
                    inv.bump('stmt:Try-except-as', h.lineno)
        if isinstance(n, ast.Raise):
            inv.bump('stmt:Raise', n.lineno)
        if isinstance(n, ast.Pass):
            inv.bump('stmt:Pass', n.lineno)
        if isinstance(n, ast.While):
            inv.bump('stmt:While', n.lineno)
        if isinstance(n, ast.With):
            inv.bump('stmt:With', n.lineno)
        if isinstance(n, ast.Assert):
            inv.bump('stmt:Assert', n.lineno)
        if isinstance(n, ast.Global):
            inv.bump('stmt:Global', n.lineno)
        if isinstance(n, ast.AugAssign):
            if isinstance(n.target, ast.Attribute):
                inv.bump('stmt:AugAssign-attr', n.lineno)
            elif isinstance(n.target, ast.Name):
                inv.bump('stmt:AugAssign-name', n.lineno)
            else:
                inv.bump('stmt:AugAssign-other', n.lineno)
        if isinstance(n, ast.Compare):
            if len(n.ops) > 1:
                inv.bump('cmp:chained', n.lineno)
            for op in n.ops:
                if not isinstance(op, (ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE)):
                    inv.bump('cmp:' + type(op).__name__, n.lineno)
        if isinstance(n, ast.BoolOp):
            inv.bump('expr:BoolOp', n.lineno)
        if isinstance(n, ast.Slice):
            inv.bump('expr:Slice', n.lineno)
        if isinstance(n, ast.JoinedStr):
            inv.bump('expr:JoinedStr', n.lineno)
        if isinstance(n, ast.ListComp):
            inv.bump('expr:ListComp', n.lineno)
        if isinstance(n, ast.DictComp):
            inv.bump('expr:DictComp', n.lineno)
        if isinstance(n, ast.SetComp):
            inv.bump('expr:SetComp', n.lineno)
        if isinstance(n, ast.GeneratorExp):
            inv.bump('expr:GeneratorExp', n.lineno)
        if isinstance(n, ast.Lambda):
            inv.bump('expr:Lambda', n.lineno)
        if isinstance(n, ast.Starred):
            inv.bump('expr:Starred', n.lineno)
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name) and f.id in BUILTINS:
                inv.bump('call:' + f.id, n.lineno)
            elif isinstance(f, ast.Attribute):
                if f.attr in HOST_METHODS:
                    inv.bump('mcall:' + f.attr, n.lineno)
                else:
                    inv.bump('mcall:user', n.lineno)
        if isinstance(n, ast.BinOp):
            op = type(n.op).__name__
            if op in ('Mod', 'FloorDiv', 'Add', 'Sub'):
                inv.bump('binop:' + op, n.lineno)
    return inv


def inventory_rows(tc_inv, front_inv):
    rows = []
    for key in tc_inv.c:
        f = front_inv.c.get(key, 0)
        rows.append(dict(key=key, tc=tc_inv.c[key], first_line=tc_inv.first.get(key),
                         front=f, new=(f == 0)))

    def rank(r):
        k = r['key']
        if k.startswith('field-implicit:'):
            return (0, 0, -r['tc'])
        if k.startswith(('field:', 'arg:', 'ret:', 'var:')):
            return (1, 0 if ('list[' in k or 'dict[' in k or 'tuple' in k) else 1, -r['tc'])
        if k.startswith(('stmt:', 'cmp:')):
            return (2, 0, -r['tc'])
        if k.startswith('call:'):
            return (3, 0, -r['tc'])
        if k.startswith('mcall:'):
            return (4, 0, -r['tc'])
        if k.startswith('binop:'):
            return (4, 1, -r['tc'])
        return (5, 0, -r['tc'])

    rows.sort(key=rank)
    return rows


def build_cases():
    cases = []

    def add(name, cat, keys, desc, body):
        cases.append(dict(name=name, cat=cat, keys=keys, desc=desc, code=HEAD + body))

    add('case_field_scalar_ann', '注解',
        ['field:int', 'field:str'],
        '类体无值注解字段（标量/字符串），self.x 在 __init__ 赋值',
        '''class N:
    x: int
    s: str
    def __init__(self) -> None:
        self.x = 1
        self.s = 'a'

def main() -> int:
    n: N = N()
    print(n.x)
    print(n.s)
    return 0
sys.exit(main())
''')

    add('case_field_list_class', '注解',
        ['field:list[class]', 'mcall:append'],
        '类字段 list[类]（typecheck.py 里 Ty.elems / Checker 表这类容器字段）',
        '''class N:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x

class Holder:
    elems: list[N]
    def __init__(self) -> None:
        self.elems = []
    def add(self, n: N) -> None:
        self.elems.append(n)
    def size(self) -> int:
        return len(self.elems)

def main() -> int:
    h: Holder = Holder()
    h.add(N(1))
    print(h.size())
    return 0
sys.exit(main())
''')

    add('case_list_list_class', '注解',
        ['arg:list[list[class]]', 'var:list[list[class]]', 'ret:list[class]'],
        '嵌套 list[list[类]] 注解（typecheck.py 2908/3834 行）',
        '''class N:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x

def f(k: list[list[N]]) -> int:
    return len(k)

def main() -> int:
    inner: list[N] = []
    inner.append(N(2))
    xs: list[list[N]] = []
    xs.append(inner)
    print(f(xs))
    return 0
sys.exit(main())
''')

    add('case_bare_class_ann', '注解',
        ['arg:class', 'ret:class', 'var:class', 'call:class'],
        '裸类名注解 + 类构造（typecheck.py 最大一类：Ty/Var/Node 等）',
        '''class Ty:
    k: str
    def __init__(self, k: str) -> None:
        self.k = k

def f(t: Ty) -> Ty:
    print(t.k)
    return t

def main() -> int:
    t: Ty = Ty('int')
    u: Ty = f(t)
    print(u.k)
    return 0
sys.exit(main())
''')

    add('case_user_method_call', '构造',
        ['mcall:user'],
        '同类方法调用 + 方法内 self 字段读写（Checker.check_module 形态）',
        '''class C:
    n: int
    def __init__(self) -> None:
        self.n = 0
    def bump(self) -> int:
        self.n += 1
        return self.n
    def run(self) -> int:
        return self.bump() + self.bump()

def main() -> int:
    c: C = C()
    print(c.run())
    return 0
sys.exit(main())
''')

    add('case_augassign_attr', '构造',
        ['stmt:AugAssign-attr'],
        '属性增量写 self.x += v（G20；typecheck.py 22 处）',
        '''class C:
    n: int
    def __init__(self) -> None:
        self.n = 0
    def bump(self) -> int:
        self.n += 1
        return self.n

def main() -> int:
    c: C = C()
    print(c.bump())
    return 0
sys.exit(main())
''')

    add('case_split_method', '方法',
        ['mcall:split', 'var:list[str]'],
        'str.split(sep) -> list[str]（typecheck.py 7 处）',
        '''def main() -> int:
    s: str = 'a:b:c'
    xs: list[str] = s.split(':')
    print(len(xs))
    print(xs[0])
    return 0
sys.exit(main())
''')

    add('case_str_conversion', '内建',
        ['call:str'],
        'str(int) 转换（typecheck.py 13 处 str(...)）',
        '''def f(e: int) -> str:
    return 'v=' + str(e)

def main() -> int:
    print(f(3))
    return 0
sys.exit(main())
''')

    add('case_try_except_as', '构造',
        ['stmt:Try', 'stmt:Try-except-as', 'stmt:Raise'],
        'try/except ... as e + raise（typecheck.py run_main 7 处 except）',
        '''def f(x: int) -> int:
    try:
        if x < 0:
            raise ValueError('neg')
        return x
    except ValueError as e:
        print('caught')
        return 0

def main() -> int:
    print(f(3))
    print(f(-1))
    return 0
sys.exit(main())
''')

    add('case_raise_value', '构造',
        ['stmt:Raise'],
        'raise 异常值（类型检查错误路径）',
        '''def f(x: int) -> int:
    if x < 0:
        raise ValueError('neg')
    return x

def main() -> int:
    print(f(1))
    return 0
sys.exit(main())
''')

    add('case_pass_stmt', '构造',
        ['stmt:Pass'],
        'pass 语句（typecheck.py 4625 行）',
        '''def f(x: int) -> int:
    if x > 0:
        return x
    else:
        pass
    return 0

def main() -> int:
    print(f(1))
    return 0
sys.exit(main())
''')

    add('case_implicit_field_emptylist', '构造',
        ['field-implicit:emptylist'],
        '无类注解的隐式字段 self.extra = []（L4 首错同型：parser.py:88 exc_types）',
        '''class N:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x
        self.extra = []
    def add(self, v: int) -> None:
        self.extra.append(v)
    def size(self) -> int:
        return len(self.extra)

def main() -> int:
    n: N = N(1)
    n.add(2)
    print(n.size())
    return 0
sys.exit(main())
''')

    add('case_for_class_list', '构造',
        ['field:list[class]', 'mcall:append'],
        'for 迭代 list[类]（G16；typecheck.py 遍历子节点/表）',
        '''class N:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x

def total(xs: list[N]) -> int:
    t: int = 0
    for e in xs:
        t += e.x
    return t

def main() -> int:
    xs: list[N] = []
    xs.append(N(1))
    xs.append(N(2))
    print(total(xs))
    return 0
sys.exit(main())
''')

    add('case_index_class_list', '构造',
        ['var:list[class]', 'mcall:append'],
        'list[类] 下标读（typecheck.py 里 by-name 表查找的主形态）',
        '''class N:
    x: int
    def __init__(self, x: int) -> None:
        self.x = x

def f(xs: list[N]) -> int:
    return xs[0].x

def main() -> int:
    xs: list[N] = []
    xs.append(N(5))
    print(f(xs))
    return 0
sys.exit(main())
''')

    add('case_boolop_heap_str', '构造',
        ['expr:BoolOp'],
        'BoolOp 堆值语义 s or default（G18；typecheck.py 524 处）',
        '''def f(s: str) -> str:
    return s or 'x'

def main() -> int:
    print(f('a'))
    print(f(''))
    return 0
sys.exit(main())
''')

    add('case_slice_str', '构造',
        ['expr:Slice'],
        'str 切片 / 步长（G19；typecheck.py 41 处）',
        '''def f(s: str) -> str:
    return s[1:3]

def main() -> int:
    print(f('abcd'))
    print('abcd'[:2])
    print('abcd'[::-1])
    return 0
sys.exit(main())
''')

    add('case_open_read_close', '内建',
        ['call:open', 'mcall:read', 'mcall:close'],
        '文件 I/O open/read/close（G8；L4 的 typecheck.run_main 读源）',
        '''def main() -> int:
    f = open('x.txt', 'r')
    s: str = f.read()
    f.close()
    print(len(s))
    return 0
sys.exit(main())
''')

    add('case_sys_stderr', '内建',
        ['mcall:write'],
        'sys.stderr.write（G5；typecheck 诊断输出）',
        '''def main() -> int:
    sys.stderr.write('e' + chr(10))
    print(1)
    return 0
sys.exit(main())
''')

    add('case_while_break_continue', '构造',
        ['stmt:While'],
        'while + break/continue（对照项；canonical 已支持）',
        '''def main() -> int:
    i: int = 0
    while i < 10:
        i += 1
        if i == 3:
            continue
        if i == 8:
            break
    print(i)
    return 0
sys.exit(main())
''')

    add('case_mod_floordiv', '内建',
        ['binop:Mod', 'binop:FloorDiv'],
        'int 取模/整除（typecheck.py 大量用 % 与 // 做位/边界判断）',
        '''def f(i: int) -> int:
    return i % 2 + i // 2

def main() -> int:
    print(f(5))
    return 0
sys.exit(main())
''')

    add('case_chained_cmp', '构造',
        ['cmp:chained'],
        '链式比较 0 <= i < n（typecheck.py 边界检查）',
        '''def f(i: int, n: int) -> int:
    if 0 <= i < n:
        return 1
    return 0

def main() -> int:
    print(f(1, 3))
    return 0
sys.exit(main())
''')

    return cases


def collect_ir_excerpt(stage0, path):
    rc, out, err = run([stage0, 'ir', '-O0', path])
    if rc != 0:
        return ''
    keep = []
    skip = ('pa_rc_mark', 'pa_rc_inc', 'pa_rc_dec', 'load.global', 'store.global',
            '; globals', 'global g', 'string #', 'slots:', 'bb0 (entry)')
    interest = ('class c', ' = field.', ' = list.', ' = dict.', ' = str.', ' = tuple.',
                ' = bin.', ' = cmp.', 'branch', 'call.rt', ' = const.', 'convert',
                'index.', ' = func.', 'func f')
    for ln in dec(out).splitlines():
        s = ln.strip()
        if not s or any(t in s for t in skip):
            continue
        if not any(t in s for t in interest):
            continue
        keep.append(s)
        if len(keep) >= 10:
            break
    return ' ; '.join(keep)[:460]


def run_cases(stage0, pc, work, cases, inv, front_inv):
    cdir = os.path.join(work, 'l4cases')
    os.makedirs(cdir, exist_ok=True)
    rows = []
    for case in cases:
        p = os.path.join(cdir, case['name'] + '.py')
        write(p, case['code'])
        s0_rc, _, s0_err = run([stage0, 'build', '-O0', '-o',
                                os.path.join(cdir, case['name'] + '.bin'), p])
        ir_rc, _, _ = run([stage0, 'ir', '-O0', p])
        canon_rc, _, canon_err = run([pc, p, os.path.join(cdir, case['name'] + '.canon.s'),
                                      '--mode=canonical'])
        nat_rc, _, nat_err = run([pc, p, os.path.join(cdir, case['name'] + '.native.s'),
                                  '--mode=native'])
        tc_key = case['keys'][0] if case['keys'] else ''
        tc_count = inv.c.get(tc_key, 0) if tc_key else 0
        tc_first = inv.first.get(tc_key) if tc_key else None
        front_count = front_inv.c.get(tc_key, 0) if tc_key else 0
        rows.append(dict(name=case['name'], cat=case['cat'], keys=list(case['keys']),
                         desc=case['desc'], path=p,
                         s0=s0_rc, s0_err=first_err(s0_err), ir=ir_rc,
                         canon=canon_rc, canon_err=first_err(canon_err),
                         native=nat_rc, native_err=first_err(nat_err),
                         ir_excerpt=(collect_ir_excerpt(stage0, p) if ir_rc == 0 else ''),
                         tc_key=tc_key, tc_count=tc_count, tc_first=tc_first,
                         front_count=front_count,
                         relevant=(tc_count > 0 or front_count > 0)))
    return rows


def analyze(stage0, pc, work, l4_first_error=''):
    global ANALYSIS_DIR
    t0 = time.time()
    ANALYSIS_DIR = os.path.join(work, 'plain_selfhost')
    os.makedirs(ANALYSIS_DIR, exist_ok=True)
    MF.emit_plain_modules(ANALYSIS_DIR)
    tc_inv = inventory(os.path.join(ANALYSIS_DIR, TYPECHECK_FILE))
    front_inv = Inv()
    for f in FRONTEND_FILES:
        sub = inventory(os.path.join(ANALYSIS_DIR, f))
        front_inv.c.update(sub.c)
        for k, v in sub.first.items():
            if k not in front_inv.first or v < front_inv.first[k]:
                front_inv.first[k] = v
    rows_inv = inventory_rows(tc_inv, front_inv)
    cases = build_cases()
    case_rows = run_cases(stage0, pc, work, cases, tc_inv, front_inv) if pc else []
    gaps = [r for r in case_rows if r['canon'] != 0 and r['relevant']]
    irrelevant_gaps = [r for r in case_rows if r['canon'] != 0 and not r['relevant']]
    gaps_native = [r for r in case_rows if r['native'] != 0]
    invalid = [r['name'] for r in case_rows if r['s0'] != 0]
    summary = dict(
        l4_first_error=l4_first_error,
        inventory_rows=len(rows_inv),
        cases=len(case_rows),
        canon_ok=len(case_rows) - len(gaps),
        gap_count=len(gaps),
        gap_items=[r['name'] for r in gaps],
        irrelevant_gap_items=[r['name'] for r in irrelevant_gaps],
        native_rejected=len(gaps_native),
        native_rejected_items=[r['name'] for r in gaps_native],
        invalid_cases=invalid,
        ms=int((time.time() - t0) * 1000),
    )
    return dict(available=True, schema='r39-l4-gaps/1', inventory=rows_inv,
                cases=case_rows, summary=summary)


def build_markdown(res):
    lines = []
    s = res['summary']
    lines.append('# R39 L4 typecheck 层缺口清单（tools/selfhost_l4_gaps.py）')
    lines.append('')
    lines.append('L4 canonical 首错：' + (s['l4_first_error'] or '-'))
    lines.append('')
    lines.append('最小 repro：%d 例；canonical 接受 %d，缺口 %d 项（%s）；'
                 'native 拒绝 %d 例。' % (
                     s['cases'], s['canon_ok'], s['gap_count'],
                     '、'.join(s['gap_items']) if s['gap_items'] else '无',
                     s['native_rejected']))
    if s['irrelevant_gap_items']:
        lines.append('')
        lines.append('> L4 源未使用、但 canonical 同样拒绝的对照项：' +
                     '、'.join(s['irrelevant_gap_items']))
    lines.append('')
    lines.append('## 1. typecheck.py 构造/注解/内建清单')
    lines.append('')
    lines.append('| 构造 | typecheck.py | 首行 | L1-L3 | 独有 |')
    lines.append('|---|---|---|---|---|')
    for row in res['inventory']:
        lines.append('| ' + row['key'] + ' | ' + str(row['tc']) + ' | ' +
                     str(row['first_line'] or '-') + ' | ' + str(row['front']) + ' | ' +
                     ('是' if row['new'] else '') + ' |')
    lines.append('')
    lines.append('## 2. 最小 repro 矩阵')
    lines.append('')
    lines.append('| case | 类别 | tc 次数(L4 源) | canonical | 首错 | native |')
    lines.append('|---|---|---|---|---|---|')
    for r in res['cases']:
        lines.append('| ' + r['name'] + ' | ' + r['cat'] + ' | ' +
                     str(r['tc_count']) + '（L4 源 ' + str(r['front_count']) + '） | ' +
                     ('接受' if r['canon'] == 0 else '拒绝') + ' | ' +
                     (r['canon_err'] or '-') + ' | ' +
                     ('接受' if r['native'] == 0 else '拒绝') + ' |')
    lines.append('')
    lines.append('## 3. 每项明细（期望 IR 形态 = stage0 ir -O0 实录）')
    lines.append('')
    for r in res['cases']:
        lines.append('### ' + r['name'] + '（' + r['cat'] + '）')
        lines.append('')
        lines.append('- 说明：' + r['desc'])
        lines.append('- typecheck.py 频次：' + str(r['tc_count']) + ' 次' +
                     ('，首行 ' + str(r['tc_first']) if r['tc_first'] else '') +
                     '；L1-L3 频次：' + str(r['front_count']))
        lines.append('- stage0 build：' + ('ok' if r['s0'] == 0 else 'fail') +
                     '；canonical：' + ('接受' if r['canon'] == 0 else '拒绝（' +
                                       r['canon_err'] + '）') +
                     '；native：' + ('接受' if r['native'] == 0 else '拒绝（' +
                                    r['native_err'] + '）'))
        lines.append('- 期望 IR：' + (r['ir_excerpt'] or '-'))
        lines.append('- 复现：' + r['path'])
        lines.append('')
    return NL.join(lines) + NL


def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get('PYADAMAS_STAGE0')
    if env:
        cands.append(env)
    cands += [os.path.join(ROOT, 'build', 'lead', 'pyadamas'),
              os.path.join(ROOT, 'build', 'dev', 'pyadamas')]
    for c in cands:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return ''


def main(argv):
    ap = argparse.ArgumentParser(description='R39 L4 typecheck 缺口清单')
    ap.add_argument('--stage0', default='', help='stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）')
    ap.add_argument('--pa-compiler', default='', help='复用已有 pa_compiler（默认现场构建）')
    ap.add_argument('--work', default='', help='work 目录（默认 mktemp）')
    ap.add_argument('--json', default='', help='额外写一份 JSON')
    args = ap.parse_args(argv)
    stage0 = resolve_stage0(args.stage0)
    if not stage0:
        sys.stderr.write('l4gaps: stage0 compiler not found (pass --stage0 or PYADAMAS_STAGE0)' + NL)
        return 2
    work = args.work or tempfile_mkdtemp()
    os.makedirs(work, exist_ok=True)
    splice = None
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    try:
        import selfhost_splice
        splice = selfhost_splice
    except Exception:
        splice = None
    if args.pa_compiler:
        pc = os.path.abspath(args.pa_compiler)
    else:
        if splice is None:
            sys.stderr.write('l4gaps: cannot import tools/selfhost_splice.py' + NL)
            return 2
        info = splice.build_pa_compiler(stage0, work)
        if info['rc'] != 0:
            sys.stderr.write('l4gaps: pa_compiler build failed: ' + info['error'][:300] + NL)
            return 2
        pc = info['exe']
    l4_first = ''
    if splice is not None:
        try:
            manifest, _internal = splice.generate_all(os.path.join(work, 'splice'), 'drop')
            l4path = manifest['layers']['L4_typecheck']['path']
            adir = os.path.join(work, 'l4attempt')
            os.makedirs(adir, exist_ok=True)
            rc, _out, err = splice.run_bytes(
                [pc, l4path, os.path.join(adir, 'L4.s'), '--mode=canonical'])
            if rc != 0:
                l4_first = splice.first_err(err, 'pa_compiler: ')
        except Exception:
            l4_first = ''
    res = analyze(stage0, pc, work, l4_first)
    s = res['summary']
    print('# L4 typecheck 缺口清单')
    print('stage0 = ' + stage0)
    print('pa_compiler = ' + pc)
    print('work = ' + work)
    print('L4 canonical 首错 = ' + (s['l4_first_error'] or '-'))
    print('minimal repro = %d, canonical ok = %d, gaps = %d, native rejected = %d' % (
        s['cases'], s['canon_ok'], s['gap_count'], s['native_rejected']))
    for r in res['cases']:
        print('  %-32s tc=%-4d canon=%-3s %s' % (
            r['name'], r['tc_count'],
            'OK' if r['canon'] == 0 else 'NG', r['canon_err'][:90]))
    report = os.path.join(work, 'report.md')
    write(report, build_markdown(res))
    write(os.path.join(work, 'summary.json'),
          json.dumps(res, indent=1, ensure_ascii=False) + NL)
    if args.json:
        write(args.json, json.dumps(res, indent=1, ensure_ascii=False) + NL)
    print('report = ' + report)
    return 0 if not s['invalid_cases'] else 1


def tempfile_mkdtemp():
    import tempfile
    return tempfile.mkdtemp(prefix='l4gaps-')


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
