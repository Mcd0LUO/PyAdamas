# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_main.py —— R73 新增段：asm 组入口 main（保持 asm.py <=1200 行）。
# 顺序契约：asm.py → asm_main.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def main() -> int:
    args: list[str] = sys.argv
    if len(args) < 3:
        sys.stderr.write("usage: asm <ir.txt> <source.py>\n")
        return 2
    irpath: str = args[1]
    srcpath: str = args[2]
    m: Module = parse_ir(irpath)
    src: Src = parse_ir_source(srcpath)
    m.srcpath = srcpath
    m.defnames = src.names
    m.deflines = src.lines
    build_class_meta(m, src)
    while len(CLASS_TYPE_NAMES) > 0:
        CLASS_TYPE_NAMES.pop()
    i: int = 0
    while i < len(m.cls_names):
        CLASS_TYPE_NAMES.append(m.cls_names[i])
        i += 1
    if len(m.funcs) == 0:
        fail("no functions in IR")
    mark_env_funcs(m)
    for f in m.funcs:
        analyze_func(m, f)
    lines: list[str] = emit_module(m)
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


sys.exit(main())
