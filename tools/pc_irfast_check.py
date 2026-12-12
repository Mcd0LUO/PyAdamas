#!/usr/bin/env python3
# tools/pc_irfast_check.py —— R59 T-SPEED：pc_irfast.py 快加载/快扫的等价性静态校验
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
#   python3 tools/pc_irfast_check.py --src tests/selfhost/asm_cases/*.py   # 由 shell 展开
import argparse
import glob
import os
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NL = chr(10)


def load_ns():
    """把 asm 组前两段 + analysis（f64_bits）+ pc_irfast 按拼接顺序 exec 进同一命名空间。"""
    sh = os.path.join(ROOT, "selfhost")
    ns = {"__name__": "pc_irfast_check"}
    for name in ("asm_parse_meta.py", "asm_parse.py", "asm_analysis.py", "pc_irfast.py"):
        with open(os.path.join(sh, name), "r", encoding="utf-8", errors="surrogateescape") as f:
            src = f.read()
        exec(compile(src, name, "exec"), ns)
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


def cmp_ir_text(ns, label, text, reps):
    parse_ir = ns["parse_ir"]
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
    tmp = "/tmp/pc_irfast_check_src.py"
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


def main(argv=None):
    ap = argparse.ArgumentParser(description="pc_irfast.py 等价性静态校验（不构建）")
    ap.add_argument("--ir", action="append", default=[], metavar="PATH",
                    help="真实 IR 文本文件（可多次；逐字段比对 + 计时）")
    ap.add_argument("--src", action="append", default=[], metavar="PATH",
                    help="源码文件（可多次；缺省 = <repo>/selfhost/*.py）")
    ap.add_argument("--reps", type=int, default=1, help="IR 计时取最小轮数（默认 1）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    ns = load_ns()
    bad = 0
    # [1] 合成语料（覆盖全部 op 分支）
    if not cmp_ir_text(ns, "SYNTH(all-op)", SYNTH_IR, 1):
        bad += 1
    # [2] 真实 IR
    for p in args.ir:
        if not os.path.isfile(p):
            print("missing IR: " + p, file=sys.stderr)
            return 2
        if not cmp_ir_text(ns, os.path.basename(p), read_ir(p), args.reps):
            bad += 1
    # [3] 源文本快扫（canonical 活字段）
    srcs = list(args.src)
    if not srcs:
        srcs = sorted(glob.glob(os.path.join(ROOT, "selfhost", "*.py")))
    nsrc = 0
    for p in srcs:
        if not os.path.isfile(p):
            print("missing src: " + p, file=sys.stderr)
            return 2
        with open(p, "r", encoding="utf-8", errors="surrogateescape") as f:
            text = f.read()
        if not cmp_src(ns, os.path.basename(p), text):
            bad += 1
        nsrc += 1
    if not args.quiet:
        print("checked: synth=1 ir=%d src=%d  diffs=%d" % (len(args.ir), nsrc, bad))
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
