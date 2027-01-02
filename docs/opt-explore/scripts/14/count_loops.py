import re, sys, collections

path = sys.argv[1]
want = sys.argv[2] if len(sys.argv) > 2 else None
lines = open(path, encoding='utf-8', errors='replace').read().splitlines()

# map .LfN label -> function name via "# ---- name ----"
name_at = {}
cur_name = None
for i, ln in enumerate(lines):
    m = re.search(r'# ---- (\S+)', ln)
    if m: cur_name = m.group(1)
    m2 = re.match(r'(\.Lf\d+):', ln)
    if m2 and cur_name:
        name_at[m2.group(1)] = (cur_name, i)

# function end = next ".seh_endproc" after its label
def end_of(start):
    for j in range(start, len(lines)):
        if '.seh_endproc' in lines[j]:
            return j
    return len(lines)

labels = {}
for i, ln in enumerate(lines):
    m = re.match(r'(\.L[A-Za-z0-9_]+):', ln)
    if m: labels[m.group(1)] = i

ins_re = re.compile(r'^\s+([a-z][a-z0-9.]*)')
ir_re = re.compile(r'#\s*%\d+\s*=\s*(\S+)')
call_re = re.compile(r'^\s+call\s+(\S+)')
br_re = re.compile(r'^\s+(j[a-z]+)\s+(\.\S+)')
mem_re = re.compile(r'(-?\d+)?\((%\w+)(?:,%\w+(?:,\d+)?)?\)')
rsp_re = re.compile(r'\((?:%rsp|%rbp)\)')

def parse_region(s, e):
    ins=[]; ir=[]
    for k in range(s,e+1):
        ln=lines[k]
        m=ins_re.match(ln)
        if m: ins.append((k, m.group(1), ln.strip()))
        mi=ir_re.search(ln)
        if mi: ir.append(mi.group(1))
    return ins, ir

for lbl,(nm,st) in name_at.items():
    if want and want not in nm: continue
    en = end_of(st)
    print(f'\n########## {nm} ({lbl} lines {st+1}-{en+1})')
    # backward branches
    for k in range(st, en):
        m = br_re.match(lines[k])
        if not m: continue
        tgt = m.group(2).rstrip(':')
        if tgt not in labels: continue
        ts = labels[tgt]
        if ts >= k: continue
        # ignore tiny plumbing: require >=3 insns and target is a block label
        ins, ir = parse_region(ts, k)
        if len(ins) < 4: continue
        calls=[call_re.match(x[2]).group(1) for x in ins if call_re.match(x[2])]
        stackmov=[x for x in ins if x[1].startswith('mov') and rsp_re.search(x[2])]
        memops=[x for x in ins if mem_re.search(x[2]) and not rsp_re.search(x[2])]
        print(f' -- loop region {tgt}..L{k+1}: {len(ins)} asm, {len(ir)} IR-ops, '
              f'stackmov={len(stackmov)} indexedmem={len(memops)} calls={len(calls)}')
        if calls: print('    calls:', collections.Counter(calls).most_common(6))
        irc = collections.Counter(ir)
        print('    IR:', dict(irc.most_common(14)))
