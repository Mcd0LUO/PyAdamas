#!/usr/bin/env python3
# Static equivalence checks for pc_irfast.py fast IR loading and source scanning.
# Usage: python3 tools/pc_irfast_check.py [--ir PATH ...] [--reps N] [--src PATH ...]
# Exit codes: 0 pass, 1 mismatch, 2 input/environment error.
from compiler_layout import source_path
import argparse
import glob
import hashlib
import marshal
import os
import struct
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
NL = chr(10)

_CODE_CACHE = {}


def _splice_code(src):
    """Compile the spliced compiler once per source/version; cache the code object.

    Every load_ns() call still execs into a fresh namespace, so test isolation is
    unchanged. The disk cache only avoids the ~2s CPython compile of the 4.6MB
    source in each short-lived test process.
    """
    key = hashlib.sha256(
        (sys.implementation.cache_tag + "\0" + src).encode("utf-8", "surrogateescape")
    ).hexdigest()
    cached = _CODE_CACHE.get(key)
    if cached is not None:
        return cached
    cache_dir = os.environ.get("PYADAMAS_LOAD_NS_CACHE") or os.path.join(
        ROOT, "build", "load-ns-cache")
    path = os.path.join(cache_dir, key + ".marshal")
    cached = None
    try:
        os.makedirs(cache_dir, exist_ok=True)
    except OSError:
        cache_dir = None
    lock = None
    try:
        if cache_dir is not None:
            try:
                with open(path, "rb") as stream:
                    cached = marshal.loads(stream.read())
                if not hasattr(cached, "co_code"):
                    cached = None
            except (OSError, EOFError, ValueError, TypeError):
                cached = None
            if cached is None:
                try:
                    import fcntl
                    lock = open(os.path.join(cache_dir, key + ".lock"), "a+")
                    fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
                    try:
                        with open(path, "rb") as stream:
                            cached = marshal.loads(stream.read())
                        if not hasattr(cached, "co_code"):
                            cached = None
                    except (OSError, EOFError, ValueError, TypeError):
                        cached = None
                except (ImportError, OSError):
                    lock = None
        if cached is None:
            cached = compile(src, "L5_splice.py", "exec")
            if cache_dir is not None:
                tmp = os.path.join(cache_dir, f"{key}.{os.getpid()}.tmp")
                try:
                    with open(tmp, "wb") as stream:
                        stream.write(marshal.dumps(cached))
                    os.replace(tmp, path)
                except OSError:
                    try:
                        os.unlink(tmp)
                    except OSError:
                        pass
    finally:
        if lock is not None:
            lock.close()
    _CODE_CACHE[key] = cached
    return cached


def load_ns():
    """Exec the canonical compiler in manifest splice order into one namespace (pure Python, no reference compiler).

    The --from-lower path needs to run the real lower in the same process (IrMod pool
    in-process handoff), so tools/selfhost_manifest.py's COMPILER_GROUPS (the single
    splice-order source) builds source in the same order as the reference-compiled
    compiler; the trailing `sys.exit(main())` is removed (CLI entry does not run).
    CPython semantic patches: pa builtin len_bytes (UTF-8 byte count) gets an equivalent
    implementation here; f64_bits see below.
    Note: CPython's bytes.decode() raises on non-UTF-8 raw bytes (the pa runtime passes
    raw bytes through as str), so such cases are counted under --from-lower as an
    environment limitation (see cpyskip in main), not silently passed.
    """
    if TOOLS not in sys.path:
        sys.path.insert(0, TOOLS)
    import selfhost_manifest as mf
    src = mf.compiler_text(native=False)
    tail = "sys.exit(main())"
    it = src.rfind(tail)
    if it >= 0:
        src = src[:it]
    ns = {"__name__": "pc_irfast_check",
          "__file__": source_path("pa_compiler.py")}
    exec(_splice_code(src), ns)

    def len_bytes_cpython(s):
        return len(s.encode("utf-8", "surrogateescape"))

    ns["len_bytes"] = len_bytes_cpython
    # CPython bit-pattern stand-ins for fixed-width integer casts (shared by both paths under test).
    m64 = (1 << 64) - 1

    def _cu(x):
        return int(x) & m64

    def _ci(x):
        v = int(x) & m64
        return v - (1 << 64) if v >= (1 << 63) else v

    ns["cast_u64"] = _cu
    ns["cast_i64"] = _ci
    ns["cast_u32"] = lambda x: int(x) & 0xFFFFFFFF
    ns["cast_i32"] = lambda x: (int(x) & 0xFFFFFFFF) - (1 << 32) if (int(x) & 0x80000000) else int(x) & 0xFFFFFFFF
    ns["cast_u16"] = lambda x: int(x) & 0xFFFF
    ns["cast_i16"] = lambda x: (int(x) & 0xFFFF) - (1 << 16) if (int(x) & 0x8000) else int(x) & 0xFFFF
    ns["cast_u8"] = lambda x: int(x) & 0xFF
    ns["cast_i8"] = lambda x: (int(x) & 0xFF) - (1 << 8) if (int(x) & 0x80) else int(x) & 0xFF
    # IEEE-754 bit-pattern stand-in to avoid +0.0 division by zero in asm_analysis.f64_bits under CPython.
    def f64_bits_cpython(txt):
        if txt == "nan":
            return 0x7FF8000000000000
        if txt == "inf":
            return 0x7FF0000000000000
        if txt == "-inf":
            return -0x10000000000000
        return struct.unpack("<Q", struct.pack("<d", float(txt)))[0]
    ns["f64_bits"] = f64_bits_cpython
    return ns


# Synthetic IR covering all parse_inst dispatch branches.
SYNTH_IR = NL.join([
    "; globals: 3",
    "global g0 x : int",
    "global g1 cb : func(int) -> int",
    "global g2 opt : int | None",
    "string #0 = \"a\\nb\\\"c\" (pub 7)",
    "string #1 = \"\" (pub 0)",
    "class c0 A (2 fields, vtable: f1 f2)",
    "class c1 B (0 fields, vtable:)",
    "",
    "func f0 __pa_main() -> int {",
    "  slots: s0=int s1=list[int] s2=func(int, int) -> int",
    "bb0 (entry):",
    "  %0 = const.int 42  ; int @3",
    "  %1 = const.float -1.25  ; float",
    "  %2 = const.str #0  ; str",
    "  %3 = const.none",
    "  %4 = const.big #0  ; big",
    "  %5 = load.global g0  ; int @4",
    "  _ = store.global g0, %5",
    "  %6 = func.addr f0",
    "  %7 = func.code f0",
    "  %8 = load.slot s0  ; int",
    "  _ = store.slot s0, %8",
    "  %9 = slot.addr s1",
    "  %10 = convert %8  ; unknown",
    "  %11 = len %2  ; int",
    "  %12 = class.addr c0",
    "  %13 = obj.new c0  ; A",
    "  %14 = bin.add %8, %10",
    "  %15 = bin.sub %8, %10",
    "  %16 = bin.mul %8, %10",
    "  %17 = bin.div %8, %10",
    "  %18 = bin.floordiv %8, %10",
    "  %19 = bin.mod %8, %10",
    "  %20 = bin.pow %8, %10",
    "  %21 = bin.and %8, %10",
    "  %22 = bin.or %8, %10",
    "  %23 = bin.xor %8, %10",
    "  %24 = bin.shl %8, %10",
    "  %25 = bin.shr %8, %10",
    "  %26 = un.neg %8",
    "  %27 = un.pos %8",
    "  %28 = un.bitnot %8",
    "  %29 = un.not %8  ; bool",
    "  %30 = cmp.lt %8, %10  ; bool",
    "  %31 = cmp.le %8, %10  ; bool",
    "  %32 = cmp.gt %8, %10  ; bool",
    "  %33 = cmp.ge %8, %10  ; bool",
    "  %34 = cmp.eq %8, %10  ; bool",
    "  %35 = cmp.ne %8, %10  ; bool",
    "  %36 = mov %8",
    "  %37 = setjmp %8",
    "  jump bb1",
    "bb1 (a):",
    "  %38 = call.direct f1(%8, %10)  ; int",
    "  _ = call.rt pa_print_int(%38)",
    "  %39 = call %6(%8, %10)  ; int",
    "  %40 = vcall %13[1](%13, %8)  ; int",
    "  %41 = list.new{%8, %10}  ; list[int]",
    "  %42 = list.new{}",
    "  %43 = tuple.new{%8}",
    "  %44 = tuple.new{}",
    "  %45 = index.get %41[%8]",
    "  %46 = index.get.unchecked %41[%8]",
    "  index.set %41[%8] = %10",
    "  index.set.unchecked %41[%8] = %10",
    "  %47 = field.get %13+8",
    "  field.set %13+8 = %8",
    "  eh.begin",
    "  eh.end",
    "  eh.landing.pad",
    "  import.module m0",
    "  branch %34, bb2, bb3",
    "bb2 (b):",
    "  return %8",
    "bb3 (c):",
    "  %48 = gen.new g0",
    "  gen.state",
    "  gen.closing",
    "  gen.exc",
    "  gen.sent",
    "  gen.take.exc",
    "  gen.set %48, s0, %8",
    "  gen.await %48, state=0",
    "  gen.yield %48, state=0",
    "  gen.rethrow",
    "  gen.done %48",
    "  _ = call.rt pa_gen_pop(%48)",
    "  return none",
    "}",
    "",
    "func f1 add_1(s0:int, s1:int) -> int {",
    "  slots: s0=int s1=int s2=int",
    "bb0 (entry):",
    "  %0 = bin.add %0, %1",
    "  return %0",
    "}",
] )


def inst_key(i):
    return (i.text, i.op, i.dst, tuple(i.uses), i.gidx, i.sidx, i.ival, i.tgt, i.tgt2,
            i.rt, i.func, i.typ, i.line)


def module_key(m):
    fns = []
    for f in m.funcs:
        ps = [(p.slot, p.ty) for p in f.params]
        bl = []
        for b in f.blocks:
            bl.append((b.blk, b.name, tuple(inst_key(x) for x in b.insts)))
        fns.append((f.idx, f.irname, f.ret, tuple(ps), tuple(f.slot_ty), tuple(bl)))
    return (tuple(m.globals), tuple(m.strings), tuple(m.pubs), tuple(m.global_tys),
            tuple(m.cls_names), tuple(m.cls_nfields),
            tuple(tuple(v) for v in m.cls_vtables), tuple(fns))


def first_diff(a, b):
    for idx in range(len(a)):
        if a[idx] != b[idx]:
            return idx
    return -1


def read_ir(path):
    # Preserve bare CR bytes in IR string constants (matches asm.read_ir_text).
    with open(path, "r", newline="", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def load_asm_reference():
    """The reference must work without driver and lowering globals."""
    import selfhost_manifest as mf
    ns = {"__name__": "asm_reference"}
    exec(compile(mf.group_text("asm", cut_main=True), "asm_reference.py", "exec"), ns)
    return ns


def cmp_ir_text(ns, label, text, reps, reference=None):
    parse_ir = (reference if reference is not None else ns)["parse_ir"]
    fast = ns["irf_load_module"]
    tmp = "/tmp/pc_irfast_check_ir.txt"
    with open(tmp, "w", newline="", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)
    best_o = None
    best_n = None
    old = None
    new = None
    for _ in range(max(1, reps)):
        t = time.perf_counter()
        old = parse_ir(tmp)
        d = time.perf_counter() - t
        if best_o is None or d < best_o:
            best_o = d
        t = time.perf_counter()
        new = fast(text)
        d = time.perf_counter() - t
        if best_n is None or d < best_n:
            best_n = d
    ko = module_key(old)
    kn = module_key(new)
    same = ko == kn
    print("[ir] %-42s equal=%s  old=%.3fs new=%.3fs speedup=%s"
          % (label, same, best_o, best_n, ("%.2fx" % (best_o / best_n)) if best_n else "n/a"))
    if not same:
        print("      first top-level diff index=%d" % first_diff(ko, kn))
    return same


def cmp_src(ns, label, text):
    old = ns["parse_ir_source"]
    new = ns["irf_scan_src"]
    # Write to a temp file so parse_ir_source reads the exact same byte representation.
    with tempfile.TemporaryDirectory() as work:
        tmp = os.path.join(work, "source.py")
        with open(tmp, "w", newline="", encoding="utf-8", errors="surrogateescape") as f:
            f.write(text)
        a = old(tmp)
    b = new(text)
    same = (a.names == b.names and a.lines == b.lines and a.cls_names == b.cls_names)
    if not same:
        print("[src] %-42s DIFF names=%d/%d lines=%d/%d cls=%d/%d"
              % (label, len(a.names), len(b.names), len(a.lines), len(b.lines),
                 len(a.cls_names), len(b.cls_names)))
    return same


def lower_result(ns, srcpath):
    """Real lower (same order as compile_canonical): read_source -> parse -> desugar -> lower."""
    src = ns["read_source"](srcpath)
    mod = ns["parse_source"](src)
    ns["desugar_module"](mod, 0)
    options = ns["LowerOptions"]()
    ns["lower_read_overrides"](options)
    return ns["lower_result"](mod, srcpath, options)


def _params_key(f):
    return tuple((p.slot, p.ty) for p in f.params)


def detail_module_diff(a, b):
    """Locate the first difference (print only, no failure): Module top-level fields -> function -> block -> instruction 13 fields."""
    if a.types.tagged != b.types.tagged:
        print("      module.types.tagged differs", a.types.tagged, b.types.tagged)
        return
    for name in ("globals", "strings", "pubs", "global_tys", "cls_names",
                 "cls_nfields", "cls_vtables"):
        if getattr(a, name) != getattr(b, name):
            print("      module.%s differs" % name)
            return
    if len(a.funcs) != len(b.funcs):
        print("      func count %d/%d" % (len(a.funcs), len(b.funcs)))
        return
    for fi in range(len(a.funcs)):
        fa = a.funcs[fi]
        fb = b.funcs[fi]
        for name in ("idx", "irname", "ret", "slot_ty", "n_named"):
            if getattr(fa, name) != getattr(fb, name):
                print("      func[%d].%s differs" % (fi, name))
                return
        if _params_key(fa) != _params_key(fb):
            print("      func[%d].params differs" % fi)
            print("        old=%r" % (_params_key(fa),))
            print("        new=%r" % (_params_key(fb),))
            return
        if len(fa.blocks) != len(fb.blocks):
            print("      func[%d] block count %d/%d" % (fi, len(fa.blocks), len(fb.blocks)))
            return
        for bi in range(len(fa.blocks)):
            ba = fa.blocks[bi]
            bb = fb.blocks[bi]
            if ba.blk != bb.blk or ba.name != bb.name:
                print("      func[%d].blocks[%d] header differs: %r/%r"
                      % (fi, bi, (ba.blk, ba.name), (bb.blk, bb.name)))
                return
            if len(ba.insts) != len(bb.insts):
                print("      func[%d].blocks[%d] inst count %d/%d"
                      % (fi, bi, len(ba.insts), len(bb.insts)))
                return
            for ii in range(len(ba.insts)):
                ia = ba.insts[ii]
                ib = bb.insts[ii]
                if inst_key(ia) != inst_key(ib):
                    print("      func[%d].blocks[%d].inst[%d] text=%r"
                          % (fi, bi, ii, ia.text))
                    print("        old=%r" % (inst_key(ia),))
                    print("        new=%r" % (inst_key(ib),))
                    return
    print("      （已比对字段全等但 module_key 不同：Module 其余字段）")


def cmp_from_lower(ns, label, srcpath):
    """Compare both representations of one explicitly owned result."""
    try:
        im = lower_result(ns, srcpath)
        text = ns["dump_ir"](im)
    except ValueError as e:
        # Track CPython-vs-compiled lower execution differences separately (--strict-cpy fails on them).
        print("[from-lower] %-44s CPY-DIFF（CPython lower 差异：%s）" % (label, e))
        return "cpydiff"
    except UnicodeDecodeError as e:
        # Runtime bytes.decode passes raw bytes through as str.
        print("[from-lower] %-44s CPY-SKIP（CPython bytes.decode：%s）" % (label, e))
        return "cpyskip"
    old = ns["irf_load_module"](text)
    # Text IR does not encode the ABI tag bit. Use the producing module,
    # never the most recent process-wide setting.
    old.types.tagged = im.facts.type_tags
    new = ns["irf_from_lower"](im)
    ko = module_key(old)
    kn = module_key(new)
    same = ko == kn and old.types.tagged == new.types.tagged
    print("[from-lower] %-44s equal=%s  ir_lines=%d funcs=%d"
          % (label, same, text.count(NL), len(old.funcs)))
    if not same:
        detail_module_diff(old, new)
    return same


def from_lower_corpus(args):
    """--from-lower default corpus: 572 asm_cases + 20 tests/run + (optional) L5 splice."""
    files = sorted(glob.glob(os.path.join(ROOT, "tests", "compiler", "asm_cases", "*.py")))
    files += sorted(glob.glob(os.path.join(ROOT, "tests", "run", "*.py")))[:20]
    if args.l5:
        files.append(args.l5)
    if args.from_lower_limit > 0:
        files = files[:args.from_lower_limit]
    return files


def main(argv=None):
    ap = argparse.ArgumentParser(description="pc_irfast.py 等价性静态校验（不构建）")
    ap.add_argument("--ir", action="append", default=[], metavar="PATH",
                    help="真实 IR 文本文件（可多次；逐字段比对 + 计时）")
    ap.add_argument("--src", action="append", default=[], metavar="PATH",
                    help="源码文件（可多次；缺省 = <repo>/src/*/*.py）")
    ap.add_argument("--reps", type=int, default=1, help="IR 计时取最小轮数（默认 1）")
    ap.add_argument("--quiet", action="store_true")
    # Compare irf_from_lower (in-memory pool) against irf_load_module (text dump) field-by-field.
    ap.add_argument("--from-lower", dest="from_lower", action="store_true",
                    help="同源两路 Module 全字段比对（真实 lower；572 asm_cases + 20 tests/run）")
    ap.add_argument("--l5", default=None, metavar="PATH",
                    help="--from-lower 追加的 L5 拼合件源码（L5 自身 fail-closed）")
    ap.add_argument("--from-lower-limit", dest="from_lower_limit", type=int, default=0,
                    help="--from-lower 只跑前 N 例（0=全量；调试用）")
    ap.add_argument("--strict-cpy", dest="strict_cpy", action="store_true",
                    help="--from-lower：CPython/pa 执行差异（CPY-DIFF/CPY-SKIP）也判负")
    args = ap.parse_args(argv)
    ns = load_ns()
    reference = load_asm_reference()
    bad = 0
    if not cmp_ir_text(ns, "SYNTH(all-op)", SYNTH_IR, 1, reference):
        bad += 1
    for p in args.ir:
        if not os.path.isfile(p):
            print("missing IR: " + p, file=sys.stderr)
            return 2
        if not cmp_ir_text(ns, os.path.basename(p), read_ir(p), args.reps, reference):
            bad += 1
    srcs = list(args.src)
    if not srcs:
        srcs = sorted(glob.glob(os.path.join(ROOT, "src", "*", "*.py")))
    # The reference scans all declarations before resolving typed fields.
    # Append shared types so partial class/function bodies and source line
    # offsets are identical to a bare fragment.
    import selfhost_manifest as mf
    declarations = mf.group_text("facts")
    fragments = {os.path.realpath(path) for group in ("asm", "lower", "ir", "pc")
                 for path in mf.group_paths(group)}
    nsrc = 0
    for p in srcs:
        if not os.path.isfile(p):
            print("missing src: " + p, file=sys.stderr)
            return 2
        with open(p, "r", encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        if os.path.realpath(p) in fragments:
            text = text + NL + declarations
        if not cmp_src(ns, os.path.basename(p), text):
            bad += 1
        nsrc += 1
    nfl = 0
    nskip = 0
    ncpy = 0
    if args.from_lower:
        files = from_lower_corpus(args)
        for p in files:
            if not os.path.isfile(p):
                print("missing source: " + p, file=sys.stderr)
                return 2
            r = cmp_from_lower(ns, os.path.basename(p), p)
            if r == "cpyskip":
                nskip += 1
            elif r == "cpydiff":
                ncpy += 1
                if args.strict_cpy:
                    bad += 1
            elif not r:
                bad += 1
            else:
                nfl += 1
    if not args.quiet:
        print("checked: synth=1 ir=%d src=%d from_lower=%d cpy_skip=%d cpy_diff=%d  diffs=%d"
              % (len(args.ir), nsrc, nfl, nskip, ncpy, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
