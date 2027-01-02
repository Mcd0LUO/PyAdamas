import re, sys, collections

path = sys.argv[1]
lines = open(path, encoding='utf-8', errors='replace').read().splitlines()

# locate functions via "# ---- name ----" and ".LfN:" / "pyadamas_fn_..."
funcs = []  # (name, start, end, label)
cur = None
name_pat = re.compile(r'# ---- (\S+)')
for i, ln in enumerate(lines):
    m = name_pat.search(ln)
    if m:
        if cur:
            cur[2] = i
        cur = [m.group(1), i, len(lines)]
        funcs.append(cur)
    if re.match(r'\.Lf\d+:', ln):
        if cur is None:
            cur = ['?', i, len(lines)]
            funcs.append(cur)
        else:
            cur[1] = i

# label definition line -> index
labels = {}
for i, ln in enumerate(lines):
    m = re.match(r'(\.L[A-Za-z0-9_]+):', ln)
    if m:
        labels[m.group(1)] = i

mnemonic_re = re.compile(r'^\s+([a-z][a-z0-9.]*)\b')
stackmem_re = re.compile(r'(-?\d+)\(%rsp\)')
call_re = re.compile(r'^\s+call\b')
mov_re = re.compile(r'^\s+mov[a-z]*\b')
jmp_re = re.compile(r'^\s+jmp\s+(\.\S+)')
jcc_re = re.compile(r'^\s+j[a-z]+\s+(\.\S+)')

def is_ins(ln):
    m = mnemonic_re.match(ln)
    return m.group(1) if m else None

def analyze(name, s, e):
    body = lines[s:e]
    insns = []
    for j, ln in enumerate(body):
        op = is_ins(ln)
        if op:
            insns.append((s+j, op, ln.strip()))
    cnt = collections.Counter(op for _, op, _ in insns)
    calls = [x for x in insns if x[1] == 'call']
    # stack memory refs in mov (spill load/store)
    stack_mov = [x for x in insns if x[1].startswith('mov') and stackmem_re.search(x[2])]
    stack_store = [x for x in stack_mov if re.search(r'%\w+\s*,\s*-?\d+\(%rsp\)', x[2])]
    stack_load = [x for x in stack_mov if re.search(r'-?\d+\(%rsp\)\s*,\s*%', x[2])]
    # indirect indexed memory (array/buffer access)
    idxmem = [x for x in insns if re.search(r'\(%r[a-z0-9]+(?:,%r[a-z0-9]+,\d+)?\)', x[2]) and not stackmem_re.search(x[2])]
    print(f'\n=== {name}: {len(insns)} insns, {len(calls)} calls, '
          f'{len(stack_mov)} stack-mov ({len(stack_load)} load/{len(stack_store)} store), '
          f'{len(idxmem)} indexed-mem ops')
    print('  top ops:', dict(cnt.most_common(10)))
    # backward unconditional jumps = loop backedges
    for li, (abs_i, op, txt) in enumerate(insns):
        m = jmp_re.match(txt)
        if not m: continue
        tgt = m.group(1).rstrip(':')
        if tgt in labels and labels[tgt] < abs_i:
            start = labels[tgt]
            # count from target label to this jmp (exclusive of jmp? include)
            region = [x for x in insns if start <= x[0] <= abs_i]
            rc = collections.Counter(x[1] for x in region)
            sm = [x for x in region if x[1].startswith('mov') and stackmem_re.search(x[2])]
            cl = [x for x in region if x[1]=='call']
            print(f'  BACKEDGE jmp->{tgt} at line {abs_i+1}: region {len(region)} insns, '
                  f'stackmov={len(sm)} calls={len(cl)} ops={dict(rc.most_common(8))}')

for name, s, e in funcs:
    analyze(name, s, e)
