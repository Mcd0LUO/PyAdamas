"""Assemble a single canonical Linux x86-64 module in contiguous spans.

The original .s remains the proof artifact. No source recompilation, dropped
functions or cached objects. Only the independent assembler jobs are split.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time


ENTRY = b"\n# ---- __pa_main (int) ----\n"
SHIMS = b"\n\t.Lshim0:\n"
TABLE = b'\n\t.section .data.rel.ro,"aw",@progbits\n\t.align 8\n.Ldbgtab:\n'
RECORDS = b"\n.Ldbg_entries:\n"
MAIN = b"\n\t.text\n\t.globl main\n"
LSDA = b"\n# ---- LSDA "
PERSONALITY = b"\n# ---- personality "
DATA = re.compile(rb"^\t?([.]L(?:str|clos|vt|big|fnname)[0-9]+):", re.M)
NOTE = b'\n\t.section .note.GNU-stack,"",@progbits\n'


def alias(label, define):
    # .set handles local spellings without textual substitution inside data.
    name = b"__pa_span_" + label[2:]
    if define:
        return b".globl %s\n.hidden %s\n.set %s,%s\n" % (name, name, name, label)
    return b".set %s,%s\n" % (label, name)


def plan(data, jobs):
    start = data.index(ENTRY)
    end = data.index(SHIMS, start)
    table = data.index(TABLE, end)
    records = data.index(RECORDS, table) + len(RECORDS)
    main = data.index(MAIN, records)
    last = data.index(b"\t.size main, .-main\n", main) + len(b"\t.size main, .-main\n")
    head = data[:start]
    file_line, = re.findall(rb"^\t[.]file 1 [^\n]+\n", head, re.M)
    cuts = [start]
    for i in range(1, jobs):
        at = data.index(b"\n# ---- ", start + (end-start)*i//jobs, end)
        if at <= cuts[-1]:
            raise ValueError("not enough independent functions")
        cuts.append(at)
    cuts.append(end)
    first = []
    rows = []
    for pos in cuts[:-1]:
        marker = b"\n.LdbgStart"
        label = data.index(marker, pos, pos+1024)
        idx = int(data[label+len(marker):data.index(b":", label)])
        first.append(idx)
        rows.append(data.index(b"\t.quad .LdbgStart%d\n" % idx, records, main))
    rows.append(main+1)
    # Validate every boundary, not just the sampled cuts.
    numbers = re.compile(rb"\n[.]LdbgStart([0-9]+):").findall(data, start, end)
    count = len(numbers)
    first.append(count)
    if (first[0] != 0 or rows[0] != records or sorted(set(first)) != first
            or numbers != [str(i).encode() for i in range(count)]):
        raise ValueError("unexpected function/debug table layout")
    debug_ids = re.compile(rb"\t[.]quad [.]LdbgStart([0-9]+)\n").findall(data, records, main)
    if numbers != debug_ids:
        raise ValueError("missing or reordered function debug row")
    # LSDA offsets are differences of local labels: keep every exception
    # record with its owning function and retain a single personality slot.
    eh = {}
    suffix = data[last:]
    if LSDA in suffix:
        begin = suffix.index(LSDA)
        pointer = suffix.index(PERSONALITY, begin)
        for entry in suffix[begin:pointer].split(LSDA)[1:]:
            key, = re.findall(rb"^([.]LLSDA[0-9]+):", entry, re.M)
            if key in eh:
                raise ValueError("duplicate LSDA")
            eh[key] = LSDA + entry
        suffix = suffix[:begin] + suffix[pointer:]
    owners = {}
    roots, = re.findall(rb"^(pyadamas[\w$]+[$]roots):", head, re.M)
    owners[roots] = 0
    for name in DATA.findall(head):
        owners[name] = 0
    for name in (b".Lstrtab", b".Lvtnamesreg", b".Ldbgtab"):
        if name+b":" in head or name == b".Ldbgtab":
            owners[name] = 0
    for rank in range(jobs):
        for index in range(first[rank], first[rank+1]):
            owners[b".Lf%d" % index] = rank
            owners[b".Lshim%d" % index] = jobs-1
    if eh:
        owners[b"DW.ref.pa_personality"] = jobs-1
    result = []
    for rank in range(jobs):
        body = data[cuts[rank]:cuts[rank+1]]
        blocks = [eh.pop(name) for name in re.findall(rb"\t[.]cfi_lsda 0x1b, ([.]LLSDA[0-9]+)\n", body)]
        prefix = head if rank == 0 else b"\t.text\n" + file_line
        debug = data[table:records] if rank == 0 else b'\n\t.section .data.rel.ro,"aw",@progbits\n'
        shims = data[end:table] if rank == jobs-1 else b""
        tail = data[main:last] if rank == jobs-1 else b""
        # The debug table is consecutive across .data.rel.ro input sections.
        content = b"".join([prefix,body,shims,debug,data[rows[rank]:rows[rank+1]],tail,*blocks,
                            suffix if rank == jobs-1 else NOTE])
        names = b"".join(alias(label, owner == rank) for label, owner in owners.items())
        result.append((names, content))
    if eh:
        raise ValueError("unclaimed LSDA")
    return result, count


def assemble(src, out, jobs, parts=False):
    started = time.monotonic()
    spans, count = plan(src.read_bytes(), jobs)
    with tempfile.TemporaryDirectory(dir=out.parent) as td:
        def one(rank):
            obj = Path(td) / f"part{rank}.o"
            names, body = spans[rank]
            subprocess.run(["clang", "-c", "-integrated-as", "-x", "assembler", "-o", obj, "-"],
                           input=names + body, check=True)
            return obj
        prepared = time.monotonic()
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            objects = list(pool.map(one, range(jobs)))
        built = time.monotonic()
        if parts:
            # The final link can consume the spans directly in canonical
            # order. The CLI needs the ordinary single relocatable object.
            for i, obj in enumerate(objects):
                os.replace(obj, out.with_name(f"{out.name}.{i}"))
        else:
            result = Path(td) / "joined.o"
            subprocess.run(["ld", "-r", "-o", result, *objects], check=True)
            os.replace(result, out)
    print(f"parallel assembler: {jobs} jobs, {count} functions, "
          f"prepare={prepared-started:.3f} asm={built-prepared:.3f} merge={time.monotonic()-built:.3f}", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, choices=range(2, 9), required=True)
    ap.add_argument("--parts", action="store_true", help="emit ordered objects for a direct link")
    ap.add_argument("--64", action="store_true")
    ap.add_argument("-c", action="store_true")
    ap.add_argument("-o", type=Path, required=True)
    ap.add_argument("source", type=Path)
    ns = ap.parse_args()
    assemble(ns.source, ns.o, ns.jobs, ns.parts)
