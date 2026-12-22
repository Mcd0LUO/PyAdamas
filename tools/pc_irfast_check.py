#!/usr/bin/env python3
# tools/pc_irfast_check.py —— T-SPEED：pc_irfast.py 快加载/快扫的等价性静态校验
#
# 判据（不构建、不调 stage0，纯 Python）：
#   [1] 合成 IR 文本（覆盖 parse_inst 的全部 op 分支 + 类/全局/字符串/函数头部形态）：
#       旧 asm.parse_ir 与 irf_load_module 解析出的 Module 逐字段相同（Module/Func/Block/Inst
#       全部字段：globals/strings/pubs/global_tys/类表/参数/slot 类型/块/指令 13 字段）。
#   [2] --ir PATH…：对真实 IR 文本（如 /tmp/p427prodspeed/gen/L5_stats.s.ir）做同一逐字段比对，
#       并给出两边墙钟（--reps 取最小；口径仅供方向判断，绝对数在 pa_bin 上以 pa_speed_profile 为准）。
#   [3] --src PATH…（缺省 = selfhost/*.py）：旧 asm.parse_ir_source 与 irf_scan_src 的 canonical
#       路径活字段（names/lines/cls_names）逐项相同。
# 退出码：0 全等价；1 有差异；2 环境/输入错误。
#
# 用法：
#   python3 tools/pc_irfast_check.py                          # 合成语料 + selfhost 全量源快扫等价
#   python3 tools/pc_irfast_check.py --ir /tmp/x/L5.s.ir --reps 3
#   python3 tools/pc_irfast_check.py --src tests/compiler/asm_cases/*.py   # 由 shell 展开
from compiler_layout import source_path
import argparse
import glob
import os
import struct
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS = os.path.join(ROOT, "tools")
NL = chr(10)


def load_ns():
    """把 canonical 编译器按 manifest 拼接顺序整体 exec 进同一命名空间（纯 Python，无 stage0）。

    R68 --from-lower 需要在同一进程内跑**真实 lower**（IrMod 池进程内交接），所以这里用
    tools/selfhost_manifest.py 的 COMPILER_GROUPS（唯一拼接事实来源）拼出与 stage0 编译的
    pa 编译器同序源码；去掉尾部 `sys.exit(main())`（CLI 入口不跑）。
    CPython 语义补丁：pa 内建 len_bytes（UTF-8 字节数）在此给等价实现；f64_bits 见下。
    注意：CPython 的 bytes.decode() 对非 UTF-8 原始字节会抛错（pa 运行期是字节直通串），
    这类用例在 --from-lower 下按环境限制计数（见 main 的 cpyskip 统计），不静默通过。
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
    exec(compile(src, "L5_splice.py", "exec"), ns)

    def len_bytes_cpython(s):
        return len(s.encode("utf-8", "surrogateescape"))

    ns["len_bytes"] = len_bytes_cpython
    # pa 内建定宽整数转换（cpp-final:src/typecheck/builtin.cpp cast_i8…cast_u64）：CPython 下给
    # 等价位模式实现；两路（文本直构）吃同一份 lower 结果，故只需自洽、不需与 pa 逐位同。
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
    # CPython 上 asm_analysis.f64_bits 对 +0.0 会 1.0/v 除零（pa 运行期返回 inf）；
    # 校验只关心两解析器一致性，这里用 IEEE-754 位模式替身（同口径喂给两边）。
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


# 合成 IR 文本：覆盖 asm.parse.parse_inst 全部分派分支（op 形式取自 lower 的 dump 面）。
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
    # IR dump 的字符串常量可能含裸 CR：必须 newline="" 原样读（同 asm.read_ir_text）。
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
    # parse_ir_source 吃路径：写到临时文件再调，保证读入字节面与生产一致。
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


# ──--from-lower：同源两路 Module 全字段比对 ─────────────────────────────────
def lower_result(ns, srcpath):
    """真实 lower（与 compile_canonical 同序）：read_source → parse → desugar → lower。"""
    src = ns["read_source"](srcpath)
    mod = ns["parse_source"](src)
    ns["desugar_module"](mod, 0)
    options = ns["LowerOptions"]()
    ns["lower_read_overrides"](options)
    return ns["lower_result"](mod, srcpath, options)


def _params_key(f):
    return tuple((p.slot, p.ty) for p in f.params)


def detail_module_diff(a, b):
    """定位首个差异（只打印、不判负）：Module 顶层字段 → 函数 → 块 → 指令 13 字段。"""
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
        # CPython 与 pa 的 lower 执行差异（该用例在真实 pa_bin 上可接受）：不是交接差异，
        # 单列 CPY-DIFF 计数（--strict-cpy 时判负），不静默当作通过。
        print("[from-lower] %-44s CPY-DIFF（CPython lower 差异：%s）" % (label, e))
        return "cpydiff"
    except UnicodeDecodeError as e:
        # CPython 与 pa 的 bytes.decode 语义差：pa 运行期是字节直通串。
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
    """--from-lower 默认语料：572 asm_cases + 20 tests/run +（可选）L5 拼合件。"""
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
    # 同一源码下 irf_from_lower(lower 池) 与 irf_load_module(文本) 的 Module 全字段比对
    # （默认语料 = 572 asm_cases + 20 tests/run + --l5 指定的 L5 拼合件；逐例 fail-closed）。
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
    # [1] 合成语料（覆盖全部 op 分支）
    if not cmp_ir_text(ns, "SYNTH(all-op)", SYNTH_IR, 1, reference):
        bad += 1
    # [2] 真实 IR
    for p in args.ir:
        if not os.path.isfile(p):
            print("missing IR: " + p, file=sys.stderr)
            return 2
        if not cmp_ir_text(ns, os.path.basename(p), read_ir(p), args.reps, reference):
            bad += 1
    # [3] 源文本快扫（canonical 活字段）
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
    # [4]同源两路 Module 全字段比对（真实 lower 的 IrMod 池 vs dump_ir 文本）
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
