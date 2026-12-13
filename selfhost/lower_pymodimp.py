# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymodimp.py —— R66 B03：纯 Python 模块 from-import 收尾段（函数内绑定局部槽、
#   *args 变长模块函数支持：接口签名/调用点打包；从 lower_pymod.py 尾段切出保每段 <=1200 行）。
# 顺序契约：lower_pymod.py → lower_pymodimp.py → lower_pymodcls.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def pymod_va_empty(m: IrMod, f: IrFn, vty: str) -> int:
    # *args 打包表（无实参也要传空表）：stage0 vararg_list 的懒建形态。
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(lty)
    if vk == 3:
        vk = 2
    z: int = e_const_int(m, f, 0)
    k: int = e_const_int(m, f, vk)
    l: int = e_call_rt(m, f, "pa_list_new", lty, [z, k])
    rc_temp_push(m, f, l)
    return l


def pymod_va_arg(m: IrMod, f: IrFn, vlist: int, v: int, aty: str, vty: str) -> int:
    # stage0 Lowerer::bind_args 的 *args 打包（src/lower/call.cpp append_vararg）：
    # 实参求值后 coerce 到元素类型 → 按元素种类 retain → 首次写入时懒建表 → append。
    v = coerce(m, f, v, aty, vty)
    lty: str = "list[" + vty + "]"
    vk: int = seq_list_kind(lty)
    if vk == 3:
        vk = 2
    if vk != 0:
        # stage0 retain_elem(v, kind)：静态堆值恒 rc_inc（**不走** fresh take ——
        # 与 move_fresh 不同，临时栈引用仍由语句水位兜底）。
        if is_heap(aty) == 1:
            rc_inc(m, f, v)
        else:
            rc_inc_unknown(m, f, v)
    if vlist < 0:
        vlist = pymod_va_empty(m, f, vty)
    hk: int = e_const_int(m, f, heap_arg_of(vty))
    e_call_rt_void(m, f, "pa_list_append", [vlist, v, hk])
    return vlist


def pymod_from_slot_bind(m: IrMod, f: IrFn, nm: str, ty: str, mod: str, mem: str) -> None:
    # 函数内 from-import：stage0 实测绑定是**局部槽**（非全局）：
    #   import.module → load extern 全局 → rc_inc → load 旧槽 → store 槽 → rc_dec 旧值。
    sl: int = fn_slot_new(f, ty)
    f.slot_names[sl] = nm
    ge: int = pymod_extern_global(m, mod, mem, ty)
    v: int = e_load_global(m, f, ge, ty)
    rc_inc(m, f, v)
    old: int = e_load_slot(m, f, sl, ty)
    e_store_slot(m, f, sl, v)
    rc_dec(m, f, old)


def pymod_fromimport(m: IrMod, f: IrFn, n: Node, env: Env) -> int:
    # from <纯 Python 模块> import a, b：import.module + 绑定初始化 IR。
    # 返回 0 = 不是纯 Python 模块（交回 R45 native 路径）。
    mod0: str = n.head[11:len(n.head) - 1]
    if pymod_is_module(mod0) == 0:
        return 0
    if pymod_ensure(m.srcpath, mod0) == 0:
        unsup("from-import " + mod0 + " (模块源未找到/接口提取失败)")
    labs: list[str] = n.labels
    j: int = 0
    while j < len(labs):
        if labs[j] == "*":
            unsup("from-import " + mod0 + " *")
        j += 1
    pymod_emit_import(m, f, mod0)
    j = 0
    while j < len(labs):
        nm: str = labs[j]
        r: int = pymod_from_row(nm)
        if r < 0:
            # R66 B03：函数内 from-import 不走模块级预扫描（只递归 IF/WHILE/FOR），
            # 按已加载的模块接口表就地登记绑定（stage0 typecheck 在函数作用域
            # 直接 declare same）。
            pymod_from_register(mod0, nm)
            r = pymod_from_row(nm)
        if r < 0:
            unsup("from-import " + mod0 + " member " + nm + " (模块成员表未建模)")
        kind: int = PY_FROM_KIND[r]
        mem: str = PY_FROM_MEM[r]
        ty: str = PY_FROM_TY[r]
        if mod_is_toplevel_label(f.label) == 0:
            # R66 B03：函数内 from-import 绑定是局部槽（stage0 实测有初始化 IR；
            # 此前按「编译期别名、无 IR」跳过，导致绑定名调用找不到槽）。
            pymod_from_slot_bind(m, f, nm, ty, mod0, mem)
            env.set(nm, ty)
            j += 1
            continue
        gi: int = gfind(m, nm)
        if gi < 0:
            unsup("from-import " + mod0 + " member " + nm + " (绑定全局缺失)")
        if kind == 1:
            ge: int = pymod_extern_global(m, mod0, mem, ty)
            v: int = e_load_global(m, f, ge, ty)
            rc_inc(m, f, v)
            old: int = e_load_global(m, f, gi, ty)
            e_store_global_raw(m, f, gi, v)
            rc_dec(m, f, old)
        elif kind == 2:
            ge2: int = pymod_extern_global(m, mod0, mem, ty)
            v2: int = e_load_global(m, f, ge2, ty)
            e_store_global_raw(m, f, gi, v2)
        j += 1
    return 1
