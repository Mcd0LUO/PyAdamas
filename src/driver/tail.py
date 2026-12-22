# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_tail.py —— pa_compiler.py 尾段按原行序切出（prodspeed CLI 增行后超 1200 行；纯文本切片）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py → pc_tail.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def main() -> int:
    args: list[str] = sys.argv
    # T-SPEED：单进程批量 canonical（<src> <out> 成对）；摊薄进程启动/运行期初始化，
    # 逐文件产物与单文件 CLI 逐字节一致（canonical harness 的预批处理用）。
    if len(args) >= 2 and args[1] == "batch":
        if len(args) < 4:
            sys.stderr.write("usage: pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]\n")
            return 2
        bi: int = 2
        bfail: int = 0
        bn: int = 0
        optb: OptOptions = OptOptions()
        while bi + 1 < len(args):
            brc: int = 0
            try:
                brc = compile_canonical(args[bi], args[bi + 1], False, optb)
            except ValueError as eb:
                sys.stderr.write("batch: " + args[bi] + ": " + str(eb) + chr(10))
                brc = 2
            if brc != 0:
                bfail += 1
            bn += 1
            bi += 2
        if bfail != 0:
            sys.stderr.write("batch: failures=" + str(bfail) + " of " + str(bn) + chr(10))
            return 1
        return 0
    # 用户 CLI（build/run/asm/check/deps/--help）在 pc_cli.py；本函数只做分派：
    # >=0 = CLI 已处理；-1 = 不是 CLI 子命令 -> 走下面的 legacy <src> <out> 路径。
    cli_rc: int = cli_main(args)
    if cli_rc >= 0:
        return cli_rc
    if len(args) < 3:
        return cli_usage()
    srcpath: str = args[1]
    outpath: str = args[2]
    stats: bool = False
    mode: str = "native"
    opt: OptOptions = OptOptions()
    i: int = 3
    while i < len(args):
        if args[i] == "--stats":
            stats = True
        elif args[i] == "--mode=native":
            mode = "native"
        elif args[i] == "--mode=canonical":
            mode = "canonical"
        elif args[i] == "--mode=auto":
            mode = "auto"
        elif args[i] == "--emit-level=o0":
            pass
        elif args[i] == "--emit-level=o2":
            sys.stderr.write("pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see docs/arch/122 §4 B1)" + chr(10))
            return 3
        elif opt_cli_parse(args[i], opt):
            # --opt / --opt-level / --opt-report / --opt-strict 的解析在 opt_pipe.py
            # （opt_cli_parse；含逗号链 --opt=licm,ifconv），本文件只做分派。
            pass
        else:
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    try:
        return compile_dispatch(srcpath, outpath, stats, mode, opt)
    except ValueError as e:
        sys.stderr.write("pa_compiler: " + str(e) + chr(10))
        return 2


sys.exit(main())
