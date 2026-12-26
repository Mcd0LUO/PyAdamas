#!/usr/bin/env python3
"""jcc_layout.py -- two-pass address-feedback padding pipeline for JCC-erratum hot branch 32B boundaries.

Background (docs/arch/89-r38-qsim14-jcc-layout.md): the layout lottery is 97% explained by
"hot taken conditional branches crossing/landing on a 32B boundary" (Intel JCC erratum); the
global assembler mitigation as -mbranches-within-32B-boundaries loses on queue_sim (+3.3%,
blunt tool), while 10 of 18 baseline benchmarks have hot taken crossing branches.

Pipeline:
  1) Compile the executable normally, collect jcnd=taken/exec with callgrind --branch-sim
     (or --static marks back-edge jccs hot statically); objdump -d finds "hot taken and
     crossing/landing on a 32B boundary" conditional branches.
  2) Map hit branches back to module cache mod.s (function name + in-function jcc ordinal
     correspond one-to-one).
  3) Before the hot jcc, find a "dead point" label (the previous instruction is jmp/ret/ud2
     => any jump lands after the label, so padding bytes are not on the executed path) and
     insert .space D,0x90; search D in [1,32) by "reassemble -> re-measure offsets" to shift
     the hot jcc out of the bad slot.
  4) Reassemble mod.o, relink after compiler cache hit; check output equivalence + filtered
     instruction sequence equivalence after stripping nops.

Scope: only patches the generated module asm; hot branches in runtime rt.o (sort_struct
bin_ins_keys, rec_memo pa_dict_set, etc.) are listed in audit and outside this tool's scope.

Usage:
  jcc_layout.py audit <exe> [--cg CG] [--cache DIR] [--json]
  jcc_layout.py patch --bench SRC.py --compiler PYADAMAS --cache DIR --cg CG -o OUT
  jcc_layout.py check <base_exe> <cand_exe>
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys

JCC = set("ja jae jb jbe je jne jle jl jg jge jo jno js jns jp jnp jc jnc jz jnz".split())
JUMPS = set("jmp ret ud2".split())
FUNC_LABEL = re.compile(r"^(pyadamas_fn_[A-Za-z0-9_]+|main)$")


def disasm(path):
    """Function list [{name,start,end,ins:[(addr,mn,ops)]}]; <func+0x..> block headers merge into the original function."""
    out = subprocess.run(["objdump", "-d", "--no-show-raw-insn", path],
                         capture_output=True, text=True, check=True).stdout
    funcs = []
    cur = None
    for line in out.splitlines():
        m = re.match(r"^([0-9a-f]+) <([^>]+)>:$", line)
        if m:
            if "+0x" in m.group(2) and cur is not None:
                continue
            cur = {"name": m.group(2), "start": int(m.group(1), 16), "ins": []}
            funcs.append(cur)
            continue
        m = re.match(r"^\s+([0-9a-f]+):\t(\S+)\s*(.*)$", line)
        if m and cur is not None:
            cur["ins"].append((int(m.group(1), 16), m.group(2), m.group(3)))
    funcs.sort(key=lambda f: f["start"])
    for i, f in enumerate(funcs):
        if i + 1 < len(funcs):
            f["end"] = funcs[i + 1]["start"]
        elif f["ins"]:
            f["end"] = f["ins"][-1][0] + 16
        else:
            f["end"] = f["start"] + 16
    return funcs


def funcs_by_name(funcs):
    d = {}
    for f in funcs:
        d.setdefault(f["name"], []).append(f)
    return d


def locate(funcs, addr):
    for f in funcs:
        if f["start"] <= addr < f["end"]:
            return f
    return None


def is_jcc(mn):
    return mn.startswith("j") and mn != "jmp" and not mn.startswith("jmp")


def jccs_of(f):
    return [(a, m) for (a, m, o) in f["ins"] if is_jcc(m)]


def violation(addr, length, align=32):
    r = addr % align
    if r + length > align:
        return "cross"
    if (addr + length) % align == 0:
        return "end"
    return None


def instr_len(f, addr):
    for (b, _, _) in f["ins"]:
        if b > addr:
            return b - addr
    return f["end"] - addr


def parse_callgrind(path):
    recs = {}
    addr = 0
    pending = None
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.rstrip("\n")
            if line.startswith("fn="):
                addr = 0
                continue
            if line.startswith("jcnd="):
                m = re.match(r"jcnd=(\d+)/(\d+)", line)
                if m and pending is not None:
                    taken, ex = int(m.group(1)), int(m.group(2))
                    if pending not in recs or ex > recs[pending][1]:
                        recs[pending] = (taken, ex)
                continue
            if not line or line.startswith(("#", "desc:", "summary:", "events:",
                                            "cfn=", "calls=", "cfi=", "cob=",
                                            "fl=", "ob=", "fi=", "fe=", "part:")):
                continue
            toks = line.split()
            if not toks:
                continue
            p = toks[0]
            if p == "*":
                pass
            elif p.startswith("+"):
                addr += int(p[1:])
            elif p.startswith("-") and len(p) > 1 and p[1:].isdigit():
                addr -= int(p[1:])
            elif re.fullmatch(r"[0-9a-fx]+", p):
                addr = int(p, 16)
            else:
                continue
            pending = addr
    return recs


def audit_hot(exe, cg=None, min_exec=100000, min_taken=10000):
    funcs = disasm(exe)
    prof = parse_callgrind(cg) if cg else {}
    hot = []
    for f in funcs:
        for (a, mn, o) in f["ins"]:
            if mn not in JCC:
                continue
            ln = instr_len(f, a)
            kind = violation(a, ln)
            if kind is None:
                continue
            taken, ex = prof.get(a, (0, 0))
            if cg and (taken < min_taken or ex < min_exec):
                continue
            hot.append({"addr": a, "mn": mn, "len": ln, "kind": kind,
                        "taken": taken, "exec": ex, "func": f["name"],
                        "off32": a % 32, "jcc_ord": jccs_of(f).index((a, mn))})
    hot.sort(key=lambda r: (-r["taken"], r["addr"]))
    return hot, funcs


def parse_asm(lines):
    items = []
    for i, l in enumerate(lines):
        s = l.strip()
        if not s:
            items.append(("blank", "", i))
        elif s.startswith("#"):
            items.append(("comment", s, i))
        elif s.startswith("."):
            if s.endswith(":") and not s.startswith((".loc", ".file")):
                items.append(("label", s[:-1], i))
            else:
                items.append(("dir", s, i))
        elif s.endswith(":"):
            items.append(("label", s[:-1], i))
        else:
            items.append(("instr", s, i))
    return items


def function_range(items, fname):
    start = None
    for k, (kind, text, li) in enumerate(items):
        if kind == "label" and text == fname:
            start = k
            break
    if start is None:
        return None
    end = len(items)
    for k in range(start + 1, len(items)):
        kind, text, li = items[k]
        if kind == "label" and FUNC_LABEL.match(text):
            end = k
            break
    return start, end


def branch_targets(items, start, end):
    labpos = {}
    for k in range(start, end):
        kind, text, li = items[k]
        if kind == "label":
            labpos[text] = k
    brs = []
    for k in range(start, end):
        kind, text, li = items[k]
        if kind != "instr":
            continue
        parts = text.split()
        mn = parts[0]
        if mn.startswith("j") and len(parts) > 1 and parts[1] in labpos:
            brs.append((k, mn, parts[1], labpos[parts[1]]))
    return labpos, brs


def enclosing_loops(brs, idx):
    res = [(t, b, lab) for (b, mn, lab, t) in brs if t < idx <= b]
    res.sort(key=lambda x: -x[0])
    return res


def dead_anchors(items, start, upto):
    out = []
    for k in range(start + 1, upto + 1):
        kind, text, li = items[k]
        if kind != "label":
            continue
        j = k - 1
        while j > start and items[j][0] in ("comment", "dir", "blank"):
            j -= 1
        if items[j][0] == "instr" and items[j][1].split()[0] in JUMPS:
            out.append((k, text))
    return out


def asm_jcc_item(items, fname, ordinal):
    r = function_range(items, fname)
    if not r:
        return None
    start, end = r
    cnt = 0
    for k in range(start + 1, end):
        kind, text, li = items[k]
        if kind != "instr":
            continue
        if is_jcc(text.split()[0]):
            if cnt == ordinal:
                return k
            cnt += 1
    return None


def assemble(src, obj):
    subprocess.run(["as", "--64", "-c", src, "-o", obj], check=True)


def find_module_for_label(cache, label):
    pat = re.compile(r"^" + re.escape(label) + r":$", re.M)
    for p in glob.glob(os.path.join(cache, "_*", "mod.s")):
        try:
            if pat.search(open(p, errors="replace").read()):
                return p
        except OSError:
            continue
    return None


def simulate(asm_path, tracked, tmpdir):
    obj = os.path.join(tmpdir, "sim.o")
    assemble(asm_path, obj)
    funcs = disasm(obj)
    byname = funcs_by_name(funcs)
    out = {}
    for key in tracked:
        fname, ordv = key
        fl = byname.get(fname)
        if not fl:
            continue
        f = fl[0]
        jl = jccs_of(f)
        if ordv >= len(jl):
            continue
        a, mn = jl[ordv]
        out[key] = ((a - f["start"]) % 32, instr_len(f, a))
    return out

def compile_base(bench, compiler, cache, out):
    env = dict(os.environ)
    env["PYADAMAS_CACHE_DIR"] = cache
    base = out + ".base"
    r = subprocess.run([compiler, "build", "-O2", bench, "-o", base],
                       env=env, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("jcc_layout: 基线编译失败: " + r.stderr[-800:])
    return base, env


def find_entry_module(cache, bench):
    src_abs = os.path.abspath(bench)
    cands = []
    for p in glob.glob(os.path.join(cache, "_*", "mod.s")):
        try:
            t = open(p, errors="replace").read()
        except OSError:
            continue
        if src_abs in t:
            return p
        if os.path.basename(bench) in t:
            cands.append(p)
    return cands[0] if cands else None


def classify_hot(base, bench, cache, cg, min_exec, min_taken):
    mods = find_entry_module(cache, bench)
    if mods is None:
        raise SystemExit("jcc_layout: 找不到 %s 的模块缓存" % bench)
    hot, funcs = audit_hot(base, cg, min_exec, min_taken)
    byname = funcs_by_name(funcs)
    mods_cache = {}
    for h in hot:
        f = byname.get(h["func"])
        if not f:
            h["where"] = "unmapped"
            continue
        # Search modcache if the function is not defined in the entry module.
        m = mods
        items = parse_asm(open(m).read().splitlines())
        if function_range(items, h["func"]) is None:
            m = None
            for p in glob.glob(os.path.join(cache, "_*", "mod.s")):
                it = parse_asm(open(p, errors="replace").read().splitlines())
                if function_range(it, h["func"]) is not None:
                    m = p
                    break
        if m is None:
            h["where"] = "runtime"
            continue
        it = mods_cache.get(m)
        if it is None:
            it = parse_asm(open(m, errors="replace").read().splitlines())
            mods_cache[m] = it
        rng = function_range(it, h["func"])
        s_cnt = sum(1 for k in range(rng[0] + 1, rng[1])
                    if it[k][0] == "instr" and is_jcc(it[k][1].split()[0]))
        if s_cnt != len(jccs_of(f[0])):
            h["where"] = "ordinal-mismatch"
            continue
        h["where"] = "generated"
        h["module"] = m
    return mods, hot


def patch(bench, compiler, cache, cg, out, min_exec=100000, min_taken=10000,
          static=False, max_fix=16, shift=0, dry_run=False, verbose=True):
    log = (lambda *a: print(*a)) if verbose else (lambda *a: None)
    # Restore pristine mod.s.orig from any previous run for reproducible baselines.
    for orig in glob.glob(os.path.join(cache, "_*", "mod.s.orig")):
        m = orig[:-5]
        shutil.copy2(orig, m)
        assemble(m, os.path.join(os.path.dirname(m), "mod.o"))
    base, env = compile_base(bench, compiler, cache, out)
    mods, hot = classify_hot(base, bench, cache, cg, min_exec, min_taken)
    gen = [h for h in hot if h.get("where") == "generated"]
    rt = [h for h in hot if h.get("where") != "generated"]
    log("jcc_layout: %s  热越界 %d（生成码 %d / 运行期或未映射 %d）"
        % (os.path.basename(bench), len(hot), len(gen), len(rt)))
    for h in hot:
        log("  taken=%-9d %#-7x %-5s off32=%-2d %-26s %s"
            % (h["taken"], h["addr"], h["mn"], h["off32"], h["func"], h.get("where")))
    moddir = os.path.dirname(mods)
    work = open(mods).read().splitlines()
    tracked = []
    for h in gen:
        fl = funcs_by_name(disasm(base)).get(h["func"])
        if not fl:
            continue
        jl = jccs_of(fl[0])
        try:
            ordv = jl.index((h["addr"], h["mn"]))
        except ValueError:
            continue
        tracked.append((h["func"], ordv))
    fixed = []
    for h in sorted(gen, key=lambda r: -r["taken"]):
        if len(fixed) >= max_fix:
            break
        fl = funcs_by_name(disasm(base)).get(h["func"])
        if not fl:
            continue
        jl = jccs_of(fl[0])
        try:
            ordv = jl.index((h["addr"], h["mn"]))
        except ValueError:
            continue
        items = parse_asm(work)
        bidx = asm_jcc_item(items, h["func"], ordv)
        if bidx is None:
            continue
        rng = function_range(items, h["func"])
        loops = enclosing_loops(branch_targets(items, rng[0], rng[1])[1], bidx)
        dead = dead_anchors(items, rng[0], bidx)
        anchor = None
        for (t, b, lab) in loops:
            for (k, nm) in dead:
                if k == t:
                    anchor = k
                    break
            if anchor is not None:
                break
        if anchor is None and dead:
            anchor = dead[-1][0]
        if anchor is None:
            log("  skip %s jcc#%d：没有死点锚点" % (h["func"], ordv))
            continue
        best = None
        at = items[anchor][2]
        for d in range(1, 32):
            cand = work[:at] + ["\t.space %d,0x90" % d] + work[at:]
            p = os.path.join(moddir, "mod.s")
            open(p, "w").write("\n".join(cand) + "\n")
            try:
                sim = simulate(p, tracked, moddir)
            except subprocess.CalledProcessError:
                continue
            score = 0
            for key, (off, ln) in sim.items():
                if violation(off, ln):
                    score += 1
            if best is None or score < best[0]:
                best = (score, d, cand)
        open(mods, "w").write("\n".join(work) + "\n")
        if best is None:
            continue
        score, d, cand = best
        work = cand
        fixed.append({"func": h["func"], "ordinal": ordv, "delta": d,
                      "score": score, "taken": h["taken"]})
        log("  patch %s jcc#%d  锚点=%s δ=%d  剩余坏槽=%d"
            % (h["func"], ordv, items[anchor][1], d, score))
    if shift:
        # Append padding at the end of module .text to shift only subsequent .text sections.
        li = None
        for i, l in enumerate(work):
            if l.strip().startswith(".size "):
                li = i
        if li is not None:
            work = work[:li + 1] + ["\t.space %d,0x90" % shift] + work[li + 1:]
            log("  --shift %d：模块 .text 尾追加 %d 字节" % (shift, shift))
    orig = mods + ".orig"
    if not os.path.exists(orig):
        shutil.copy2(mods, orig)
    open(mods, "w").write("\n".join(work) + "\n")
    if dry_run:
        return {"fixed": fixed, "hot": hot, "mods": mods}
    assemble(mods, os.path.join(moddir, "mod.o"))
    r = subprocess.run([compiler, "build", "-O2", bench, "-o", out],
                       env=env, capture_output=True, text=True)
    if r.returncode != 0:
        shutil.copy2(orig, mods)
        assemble(mods, os.path.join(moddir, "mod.o"))
        raise SystemExit("jcc_layout: 重链失败（已回滚）: " + r.stderr[-800:])
    return {"fixed": fixed, "hot": hot, "mods": mods, "base": base, "cand": out}


def normalize_disasm(path):
    funcs = disasm(path)
    out = {}
    for f in funcs:
        seq = []
        for (a, mn, ops) in f["ins"]:
            if mn.startswith("nop"):
                continue
            if mn == "xchg" and ops.replace(" ", "") == "%ax,%ax":
                continue
            if mn in ("data16", "cs", "ds", "ss", "es", "fs", "gs", "rex",
                      "rex.W", "rex.WRX", "rex.R", "rex.RX", "rex.X"):
                continue
            ops2 = ops.split("#")[0]
            ops2 = re.sub(r"<[^>]*>", "", ops2)
            ops2 = re.sub(r"0x[0-9a-f]+", "ADDR", ops2)
            ops2 = re.sub(r"\b[0-9a-f]{3,}\b", "ADDR", ops2)
            seq.append((mn, ops2))
        out[f["name"]] = seq
    return out


def check(base_exe, cand_exe):
    ok = True
    rb = subprocess.run([base_exe], capture_output=True)
    rc = subprocess.run([cand_exe], capture_output=True)
    if rb.returncode != rc.returncode or rb.stdout != rc.stdout:
        print("check: 输出不一致（rc %d/%d, %d/%d 字节）"
              % (rb.returncode, rc.returncode, len(rb.stdout), len(rc.stdout)))
        ok = False
    else:
        print("check: 输出等价（rc=%d, %d 字节）" % (rb.returncode, len(rb.stdout)))
    nb = normalize_disasm(base_exe)
    nc = normalize_disasm(cand_exe)
    diffs = 0
    for name, seq in nb.items():
        other = nc.get(name)
        if other is None:
            if name.startswith("pyadamas_fn_") or name == "main":
                print("check: 候选缺少函数 %s" % name)
                ok = False
            continue
        if seq != other:
            diffs += 1
            if diffs <= 3:
                print("check: 指令序列不同：%s（%d vs %d 条非 nop）"
                      % (name, len(seq), len(other)))
    if diffs:
        ok = False
    print("check: 指令序列%s（nop/对齐过滤后逐条比较）"
          % ("等价" if diffs == 0 else ("不等价 %d 个函数" % diffs)))
    return ok


def main():
    ap = argparse.ArgumentParser(description="JCC 热分支两遍地址反馈 padding 管线")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("audit")
    a.add_argument("exe")
    a.add_argument("--cg")
    a.add_argument("--min-exec", type=int, default=100000)
    a.add_argument("--min-taken", type=int, default=10000)
    a.add_argument("--json", action="store_true")
    p = sub.add_parser("patch")
    p.add_argument("--bench", required=True)
    p.add_argument("--compiler", required=True)
    p.add_argument("--cache", required=True)
    p.add_argument("--cg")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--min-exec", type=int, default=100000)
    p.add_argument("--min-taken", type=int, default=10000)
    p.add_argument("--max-fix", type=int, default=16)
    p.add_argument("--shift", type=int, default=0)
    p.add_argument("--dry-run", action="store_true")
    c = sub.add_parser("check")
    c.add_argument("base")
    c.add_argument("cand")
    args = ap.parse_args()
    if args.cmd == "audit":
        hot, funcs = audit_hot(args.exe, args.cg, args.min_exec, args.min_taken)
        if args.json:
            print(json.dumps(hot, ensure_ascii=False, indent=2))
        else:
            print("%s: 热越界条件分支 %d" % (args.exe, len(hot)))
            for h in hot:
                print("  taken=%-9d %#-7x %-5s len=%-2d off32=%-2d %s"
                      % (h["taken"], h["addr"], h["mn"], h["len"], h["off32"], h["func"]))
        return 0
    if args.cmd == "check":
        return 0 if check(args.base, args.cand) else 1
    if args.cmd == "patch":
        res = patch(args.bench, args.compiler, args.cache, args.cg, args.out,
                    args.min_exec, args.min_taken, max_fix=args.max_fix,
                    shift=args.shift, dry_run=args.dry_run)
        print("jcc_layout: fixed=%d  gen_hot=%d  rt_hot=%d  mod=%s"
              % (len(res["fixed"]),
                 sum(1 for h in res["hot"] if h.get("where") == "generated"),
                 sum(1 for h in res["hot"] if h.get("where") != "generated"),
                 os.path.basename(os.path.dirname(res["mods"]))))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())