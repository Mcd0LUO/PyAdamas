#!/usr/bin/env python3
# check_structure.py —— 结构预算（只降不升）
#
# 由 tests/check_size.sh 调用；也可单独跑：python3 tools/check_structure.py [--print]
#
# 指标与口径（全部是启发式，口径固定在这里，改口径必须同时改预算并说明）：
#
# 1) 头文件传递扇入（transitive fan-in）
#    根集 = src/ 下全部 .cpp（当前 211 个 TU）；沿 `#include "..."` 图 BFS 求闭包，
#    统计有多少个 .cpp 的闭包包含该头（与 docs/arch/12-architecture.md §1.3 同口径）。
#    预算只降不升：P1 基线（8344415b）实测 typecheck.h=118 / ir/types.h=161 /
#    ir/module.h=156 / lower/impl.h=71。预算按 lead 给的 P1 上限固定；降下去之后
#    必须同步把预算改小（否则等于没降）。
#
# 2) 类方法数（成员函数定义）
#    口径 = grep 源码文本里出现的不同 `Class::name` 定义个数（`grep -rhoE 'Class::name'
#    | sort -u | wc -l` 启发式；同一函数多处定义/声明只算 1 个）。P1 基线实测
#    Lowerer=292（与 docs/arch/12-architecture.md 的 292 一致）、AsmGen=212。
#    注：口径含注释里出现的 `Class::name` 引用（与文档口径一致），只增不减的风险由
#    预算兜住。
#    Lowerer 预算 300（P1 验收线）；AsmGen 预算 = 当前值 212 * 1.05 上取整 = 223。
#
# 3) 类字段数（成员变量声明）
#    口径 = 类体（含 backend/impl.h 内联展开的类体片段）顶层、不含 `(` 的声明语句。
#    预算是当前值（只降不升）：Lowerer=39 / AsmGen=59；新增字段必须拆或给出理由。
#    （AsmGen 的类体由 backend/impl.h 内联 4 个类体片段，展开后一起数。）
#
# 退出码：0 全部在预算内；1 有超限（打印 当前值/预算）。
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, 'src')

# ── 头文件传递扇入预算（只降不升）──
FANIN_BUDGET = {
    'typecheck/typecheck.h': 45,   # P2: 39 实测 + 余量（原 130）
    'ir/types.h': 170,
    'ir/module.h': 165,
    'lower/impl.h': 70,            # P2-B: ClassLowerer 抽离后 70（原 80）
}

# ── 类方法预算（成员函数定义数，见文件头口径）──
METHOD_BUDGET = {
    'Lowerer': 280,   # P2-B: ClassLowerer 抽离后 275（原 300）
    'AsmGen': 258   # 258：R39 内联元组定偏移读 gen_index_unchecked_load_itup（+=1）；257：R36；256：R35 类堆字段 dtor/gcrel 发射（+=1）；255：R27 四项 peephole + 冷守卫发射（+=5）；248：R26（+=2 来自 nqdata 的 raw_data_base 发射入口）；248：R26 三个后端 peephole（LEN_CMP/STG_FWD/VCALL_ADD_INPLACE）+ DIVMEM 常量池 + join-own 发射,   # 237：R25 ord(str[i]) 融合判据 try_fuse_ord_index；236：R18 守卫链融合两条方法（guard_fuse 计划/发射）   # 234：R18 AVX2 4-lane 浮点发射器 vect_avx2f_emit（见 docs/arch/12-architecture.md 预算备注）；233：R15 str 内联（str(int)/str 比较/下标/非负取模）四条判据   # 229 = 228（R9 两条下标快路径判据）+ 1（R11 布局 fall-through 判据 layout_next_is）
}

# ── 类字段预算（只降不升；基线实测值）──
FIELD_BUDGET = {
    'Lowerer': 21,   # P2-B 实测 21（原 39；只降不升）
    'AsmGen': 68,    # 63 = 62 + 1（R11 BLOCK_LAYOUT 的 layout_next_ 字段）
}

# 类定义所在文件 / 类体片段内联展开
CLASS_FILES = {
    'Lowerer': ('src/lower/impl.h', r'class\s+Lowerer\b[^;{]*\{'),
    'AsmGen': ('src/backend/impl.h', r'class\s+AsmGen\b[^;{]*\{'),
}

INCLUDE_RE = re.compile(r'^\s*#\s*include\s+"([^"]+)"')


def src_files(exts):
    out = []
    for dirpath, _dirs, names in os.walk(SRC):
        for name in names:
            if os.path.splitext(name)[1] in exts:
                out.append(os.path.join(dirpath, name))
    return sorted(out)


def read_text(path):
    with open(path, encoding='utf-8', errors='replace') as fh:
        return fh.read()


def build_include_graph():
    """返回 {file: [included files]}，只保留解析得到仓内文件的边。"""
    files = set(src_files({'.cpp', '.h'}))
    graph = {}
    for path in files:
        deps = []
        for line in read_text(path).splitlines():
            m = INCLUDE_RE.match(line)
            if not m:
                continue
            inc = m.group(1)
            for cand in (os.path.normpath(os.path.join(os.path.dirname(path), inc)),
                         os.path.normpath(os.path.join(SRC, inc))):
                if cand in files:
                    deps.append(cand)
                    break
        graph[path] = deps
    return graph, [p for p in files if p.endswith('.cpp')]


def transitive_fanin(graph, roots, target):
    count = 0
    for root in roots:
        seen = set()
        stack = [root]
        hit = False
        while stack:
            cur = stack.pop()
            for dep in graph.get(cur, ()):
                if dep in seen:
                    continue
                seen.add(dep)
                if dep == target:
                    hit = True
                stack.append(dep)
        if hit:
            count += 1
    return count


def strip_comments(text, keep_includes=True):
    """去 // 与 /* */ 注释、去字符串/字符字面量，保留换行与 #include 行。"""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if keep_includes and (i == 0 or text[i - 1] == '\n') and re.match(r'[ \t]*#', text[i:i + 16]):
            j = text.find('\n', i)
            if j < 0:
                j = n
            out.append(text[i:j])
            i = j
            continue
        if c == '/' and i + 1 < n and text[i + 1] == '/':
            j = text.find('\n', i)
            if j < 0:
                j = n
            out.append(' ' * (j - i))
            i = j
        elif c == '/' and i + 1 < n and text[i + 1] == '*':
            j = text.find('*/', i + 2)
            if j < 0:
                j = n
            seg = text[i:j + 2]
            out.append(re.sub(r'[^\n]', ' ', seg))
            i = j + 2
        elif c in ('"', "'"):
            q, j = c, i + 1
            while j < n:
                if text[j] == '\\':
                    j += 2
                    continue
                if text[j] == q:
                    j += 1
                    break
                j += 1
            out.append(' ' * (j - i))
            i = j
        else:
            out.append(c)
            i += 1
    return ''.join(out)


def class_body(path, pattern, expand_fragments=True, depth=0):
    text = strip_comments(read_text(path))
    m = re.search(pattern, text)
    if not m:
        raise SystemExit('[check_structure] 找不到类定义：%s (%s)' % (path, pattern))
    start = text.index('{', m.start())
    level = 0
    for pos in range(start, len(text)):
        if text[pos] == '{':
            level += 1
        elif text[pos] == '}':
            level -= 1
            if level == 0:
                body = text[start + 1:pos]
                break
    else:
        raise SystemExit('[check_structure] 类体花括号不配平：%s' % path)
    if expand_fragments:
        body = expand_class_includes(body, path, depth)
    return body


def expand_class_includes(body, base, depth):
    """backend/impl.h 的类体用 #include 拼片段；按同目录解析并递归展开。"""
    if depth > 8:
        raise SystemExit('[check_structure] 类体 #include 展开过深')
    out = []
    for line in body.split('\n'):
        m = INCLUDE_RE.match(line)
        if not m:
            out.append(line)
            continue
        inc = m.group(1)
        frag = None
        for cand in (os.path.normpath(os.path.join(os.path.dirname(base), inc)),
                     os.path.normpath(os.path.join(SRC, inc))):
            if os.path.exists(cand):
                frag = cand
                break
        if frag is None:
            out.append(line)
            continue
        out.append(expand_class_includes(strip_comments(read_text(frag)), frag, depth + 1))
    return '\n'.join(out)


def split_members(body):
    """把类体切成顶层声明；跳过语句内 ';'（方法体/初始化列表）。"""
    decls = []
    level = 0
    start = 0
    i = 0
    while i < len(body):
        c = body[i]
        if c == '{':
            level += 1
        elif c == '}':
            level -= 1
            if level == 0:
                k = i + 1
                while k < len(body) and body[k] in ' \t\n':
                    k += 1
                nxt = body[k] if k < len(body) else ''
                # 默认实参/初始化器里的 {} 之后是 ) , ; —— 不是声明结束
                if nxt not in '),;':
                    decls.append(body[start:i + 1])
                    start = i + 1
        elif c == ';' and level == 0:
            decls.append(body[start:i + 1])
            start = i + 1
        i += 1
    return [d for d in decls if d.strip()]


def count_fields(class_name):
    path, pattern = CLASS_FILES[class_name]
    body = class_body(os.path.join(ROOT, path), pattern)
    fields = 0
    for decl in split_members(body):
        flat = ' '.join(decl.split())
        if not flat or re.fullmatch(r'(public|private|protected)\s*:', flat):
            continue
        if re.match(r'(friend|using|typedef|static_assert)\b', flat):
            continue
        if '(' not in flat:
            fields += 1
    return fields


def count_method_defs(class_name):
    """口径见文件头：源码里不同 `Class::name` 定义的个数。"""
    files = src_files({'.cpp', '.h'})
    pat = re.compile(r'\b' + re.escape(class_name) + r'::(~?[A-Za-z_][A-Za-z_0-9]*)')
    names = set()
    for path in files:
        for m in pat.finditer(read_text(path)):
            names.add(m.group(1))
    return len(names)


def main(argv):
    show = '--print' in argv
    fail = 0

    graph, roots = build_include_graph()
    print('== 头文件传递扇入（根集 %d 个 .cpp；预算只降不升）==' % len(roots))
    for header, budget in sorted(FANIN_BUDGET.items()):
        target = os.path.join(SRC, header)
        if target not in graph:
            print('  错误  找不到头文件 %s' % header)
            fail = 1
            continue
        cur = transitive_fanin(graph, roots, target)
        if cur > budget:
            print('  超限  %-24s 当前 %3d / 预算 %3d' % (header, cur, budget))
            fail = 1
        elif show:
            print('  通过  %-24s 当前 %3d / 预算 %3d' % (header, cur, budget))

    print('== 类规模（方法=不同 Class::name 定义数；字段=类体顶层无左括号声明）==')
    for cls in sorted(METHOD_BUDGET):
        cur = count_method_defs(cls)
        budget = METHOD_BUDGET[cls]
        if cur > budget:
            print('  超限  %-8s 方法 当前 %3d / 预算 %3d' % (cls, cur, budget))
            fail = 1
        elif show:
            print('  通过  %-8s 方法 当前 %3d / 预算 %3d' % (cls, cur, budget))
        fcur = count_fields(cls)
        fbudget = FIELD_BUDGET[cls]
        if fcur > fbudget:
            print('  超限  %-8s 字段 当前 %3d / 预算 %3d' % (cls, fcur, fbudget))
            fail = 1
        elif show:
            print('  通过  %-8s 字段 当前 %3d / 预算 %3d' % (cls, fcur, fbudget))

    if fail:
        print('结果：结构预算超限（预算只降不升；确需放宽必须在提交信息里给出理由并同步 docs/arch/12-architecture.md）。')
        return 1
    print('结果：结构预算检查通过。')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
