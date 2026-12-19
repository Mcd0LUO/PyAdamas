"""Link the annotated compiler units using the pinned R89 canonical assembly ABI.

Unit 0 owns all module initialization, public slots, vtables and constructors.
Workers retain private literal pools, unwind data, shims and debug locations.
Each .LfN is bound by *name*, never by another unit's local numbering. The
ordinary CLI and the serial bootstrap do not use this adapter.
"""
import hashlib
import re


FUNCTION = re.compile(rb"^# ---- (\w+)_(\d+) [^\n]* ----\n", re.M)
VTABLE = re.compile(rb"^[.]Lvt(\d+):$", re.M)
FN_REF = re.compile(rb"[.]Lf(\d+)\b")
ENTRY = b"\n# ---- __pa_main (int) ----\n"
SHIMS = b"\t.Lshim0:\n"
DEBUG = b"\n.Ldbgtab:\n"
MAIN = b"\n\t.globl main\n"
MAIN_END = b"\t.size main, .-main\n"
REGISTER = b"\tcall pa_static_strs_init\n"


def split(data, marker):
    left, found, right = data.partition(marker)
    if not found or marker in right:
        raise ValueError(f"unexpected seed ABI: expected one {marker!r}")
    return left, right


def alias(local, public, define, coff=False):
    if define:
        if coff:
            return b".globl %s\n.set %s,%s\n" % (public, public, local)
        return b".globl %s\n.hidden %s\n.set %s,%s\n" % (public, public, public, local)
    return b".set %s,%s\n" % (local, public)


def debug_table(table, active, count):
    # Original line labels remain local to each object. Do not retain records
    # for discarded declaration bodies, or binary search sees invalid PCs.
    _, rows = split(table, b".Ldbg_entries:\n")
    token = b"\t.quad .LdbgStart"
    groups = rows.split(token)
    if len(groups) != count+1 or groups[0]:
        raise ValueError("debug function count differs from the symbol table")
    keep = []
    for index, group in enumerate(groups[1:]):
        number, _, _ = group.partition(b"\n")
        if int(number) != index:
            raise ValueError("non-monotonic debug records")
        if number in active:
            keep.extend((token, group))
    data = b"".join(keep)
    size = data.count(b"\t.long ") // 2
    return (DEBUG + b"\t.quad .Ldbfile\n\t.quad .Ldbg_entries\n\t.quad %d\n.Ldbg_entries:\n" % size
            + data + b"\n\t.text\n")


def assemble_unit(data, unit, total, target="x86_64-sysv"):
    if b"\r\n" in data:
        data = data.replace(b"\r\n", b"\n")
    coff = target == "x86_64-win64"
    index = unit.index
    master = index == 0
    head, tail = split(data, ENTRY)
    bodies, tail = split(tail, SHIMS)
    shims, tail = split(tail, DEBUG)
    debug, main = split(tail, MAIN)
    if coff:
        ret_mark = b"\tpopq %rbp\n\tret\n"
        if ret_mark not in main:
            raise ValueError("unexpected seed ABI: expected win64 main epilogue")
        unwind = b""
    else:
        _, unwind = split(main, MAIN_END)
    matches = list(FUNCTION.finditer(bodies))
    names = {m[2]: m[1] for m in matches}
    if not names or len(names) != len(matches) or len(set(names.values())) != len(names):
        raise ValueError("missing or ambiguous function identity in bootstrap unit")
    literals, rest = split(head, b"\n\t.bss\n")
    tables, closure = split(rest, b"\n.Lclos0:\n")
    _, layout = split(tables, b".Lvtmeta0:\n")
    canonical = FN_REF.sub(lambda m: names[m[1]], layout)
    layout_id = hashlib.sha256(canonical).hexdigest()
    # A symbol alias exposes the exact vtable address, not a copy of it.
    if master:
        out = [head, b"\n", bodies[:matches[0].start()]]
    else:
        clos_sec = b'\n\t.section .rdata,"dr"\n\t.align 8\n.Lclos0:\n' if coff else b'\n\t.section .data.rel.ro,"aw",@progbits\n\t.align 8\n.Lclos0:\n'
        out = [literals, clos_sec, closure, b"\n.set .Lf0,main\n"]
    for vt in VTABLE.findall(tables):
        out.append(alias(b".Lvt"+vt, b"pa_cgu_vt_"+vt, master, coff))
    active = {b"0"} if master else set()
    wanted = {name.encode() for name in unit.owned}
    imports = {name.encode() for name in unit.imports}
    if not imports.issubset(names.values()) or imports & wanted:
        raise ValueError(f"unexpected imported symbol set in unit {index}")
    for i, match in enumerate(matches):
        name, number = match.groups()
        # Generated constructors and dataclass helpers are emitted by the
        # entry unit only. Lexically nested functions follow their parent.
        define = name in wanted or (master and name not in imports)
        local = b".Lf" + number
        if define:
            wanted.discard(name)
        out.append(alias(local, b"pa_cgu_fn_"+name, define, coff))
        if define:
            end = matches[i+1].start() if i+1 < len(matches) else len(bodies)
            body = bodies[match.start():end]
            if b"\n"+local+b":\n" not in body or ((b"\t.cfi_endproc" not in body) if not coff else (b"\n.LdbgEnd"+number+b":\n" not in body)):
                raise ValueError(f"unexpected canonical function boundary: {name!r}")
            active.add(number)
            out.append(body)
    if wanted:
        raise ValueError(f"missing functions in unit {index}: {sorted(wanted)!r}")
    out.extend((SHIMS, shims, debug_table(debug, active, len(matches)+1)))
    init, after = split(main, REGISTER)
    if master:
        out.extend((MAIN, init))
        for worker in range(1, total):
            out.append(b"\tcall pa_cgu_register_%d\n" % worker)
        out.extend((REGISTER, after))
    elif coff:
        symbol = b"pa_cgu_register_%d" % index
        _, load = split(init, b"\tleaq .Lstrtab")
        out.extend((b".globl %s\n%s:\n" % (symbol, symbol),
                    b"\tsubq $40, %rsp\n\tleaq .Lstrtab", load,
                    b"\tleaq .Ldbgtab(%rip), %rcx\n\tcall pa_debug_register\n",
                    b"\taddq $40, %rsp\n\tret\n", unwind))
    else:
        # Register each object's literal pool and debug table once, before
        # any user code. Follow the SysV stack alignment rule for calls.
        symbol = b"pa_cgu_register_%d" % index
        _, load = split(init, b"\tleaq .Lstrtab")
        out.extend((b".globl %s\n.hidden %s\n%s:\n" % (symbol, symbol, symbol),
                    b"\tsubq $8, %rsp\n\tleaq .Lstrtab", load,
                    b"\tleaq .Ldbgtab(%rip), %rdi\n\tcall pa_debug_register\n",
                    b"\taddq $8, %rsp\n\tret\n", unwind))
    return b"".join(out), layout_id
