# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_tail.py —— R57：pa_compiler.py 尾段按原行序切出（prodspeed CLI 增行后超 1200 行；纯文本切片）。
# 顺序契约：pc_base.py → pc_native.py → pa_compiler.py → pc_tail.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
            return 2
        i += 1
    try:
        return compile_dispatch(srcpath, outpath, stats, mode)
    except ValueError as e:
        sys.stderr.write("pa_compiler: " + str(e) + chr(10))
        return 2


sys.exit(main())
