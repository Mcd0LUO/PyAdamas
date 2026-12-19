# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_main.py ——新增段：asm 组入口 main（保持 asm.py <=1200 行）。
# 顺序契约：asm.py → asm_main.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def main() -> int:
    args: list[str] = sys.argv
    target: str = TARGET_SYSV.name
    pos: list[str] = []
    ai: int = 1
    while ai < len(args):
        a: str = args[ai]
        if a.startswith("--target="):
            nt: str = normalize_target_name(a[9:])
            if nt == "":
                sys.stderr.write("unknown target: " + a[9:] + " (expected " + target_names_text() + ")\n")
                return 2
            target = nt
        elif a == "--target" and ai + 1 < len(args):
            ai += 1
            nt2: str = normalize_target_name(args[ai])
            if nt2 == "":
                sys.stderr.write("unknown target: " + args[ai] + " (expected " + target_names_text() + ")\n")
                return 2
            target = nt2
        else:
            pos.append(a)
        ai += 1
    if len(pos) < 2:
        sys.stderr.write("usage: asm [--target=<t>] <ir.txt> <source.py>\n")
        return 2
    irpath: str = pos[0]
    srcpath: str = pos[1]
    m: Module = parse_ir(irpath)
    bind_output_plan_target(m.plan, target)
    src: Src = parse_ir_source(srcpath)
    m.srcpath = srcpath
    m.defnames = src.names
    m.deflines = src.lines
    build_class_meta(m, src)
    if len(m.funcs) == 0:
        fail("no functions in IR")
    mark_env_funcs(m)
    for f in m.funcs:
        analyze_func(m, f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
