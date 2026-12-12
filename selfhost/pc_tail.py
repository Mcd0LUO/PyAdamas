# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_tail.py —— R57：pa_compiler.py 尾段按原行序切出（prodspeed CLI 增行后超 1200 行；纯文本切片）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py → pc_tail.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    outpath: str = args[2]
    stats: bool = False
    mode: str = "native"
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
        elif opt_cli_parse(args[i]) == 1:
            # R56：--opt / --opt-level / --opt-report / --opt-strict 的解析在 opt_pipe.py
            # （opt_cli_parse；含逗号链 --opt=licm,ifconv），本文件只做分派。
            pass
        else:
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    try:
        return compile_dispatch(srcpath, outpath, stats, mode)
    except ValueError as e:
        sys.stderr.write("pa_compiler: " + str(e) + chr(10))
        return 2


sys.exit(main())
