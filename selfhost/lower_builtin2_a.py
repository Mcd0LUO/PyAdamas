# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builtin2_a.py —— R74 从 lower_builtin2.py 尾段切出（原行 1191-1229：
# 内置枚举/迭代助手 gen_enumerate_call 等；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_builtin2.py → lower_builtin2_a.py → lower_builtin3.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
    return 0


def builtin_name_free(m: IrMod, f: IrFn, nm: str) -> int:
    # stage0 is_builtin：名字没有被用户函数/局部槽/全局绑定遮蔽。
    if fn_find(m, nm) > 0:
        return 0
    if fn_slot_find(f, nm) >= 0:
        return 0
    if gfind(m, nm) >= 0:
        return 0
    return 1


def gen_enumerate_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 builtin_seq.cpp enumerate：start 先求值，再物化源为 list，最后
    # pa_enumerate_list[_start]（结果 list[tuple[int, elem]]）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 2:
        unsup("enumerate() takes 1 or 2 arguments")
    estart: int = e_const_int(m, f, 0)
    if len(args) == 2:
        st: str = expr_type(m, env, args[1])
        if st != IR_INT and st != IR_BOOL:
            unsup("enumerate() start must be an int")
        sv: int = gen_expr(m, f, env, args[1])
        estart = coerce(m, f, sv, st, IR_INT)
    se: list[str] = [""]
    # 空 list 字面量作 enumerate 实参时 stage0 保持元素洞 list[unknown]（typed
    # literal；与 zip 的 zip_seq_lower 同口径），否则会按外层 expect 定型成
    # list[int]，导致 enumerate/list() 结果元素类型与 print 路径全段 IR 漂移。
    x: int = 0
    if args[0].kind == "SEQ" and args[0].head == "List" and len(args[0].kids) == 0:
        ex0: str = m.expect
        m.expect = "list[unknown]"
        x = seq_as_list_lower(m, f, env, args[0], se)
        m.expect = ex0
    else:
        x = seq_as_list_lower(m, f, env, args[0], se)
