# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_io.py —— T-COV B05 新增段（标准库/file-io 面：bytes 字面量的
#   非 ASCII 原始字节 IR 口径、for 文件对象迭代、pathlib 元素迭代/变长 tuple、
#   f-string 的 Path/容器格式化转换）。
# 顺序契约：lower_set.py → lower_io.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── T-COV B05：bytes 字面量（非 ASCII 原始字节）与 file/io 迭代面 ──────────
# stage0 对照：旧 lower/constant.cpp（已移除；bytes 常量进入 IR string 池时是**原始字节**，
# pub = 字节数）、cpp-final:src/lower/stmt_with.cpp::lower_for_file（文件对象 for 迭代：
# for.file.check/body/end 三块 + pa_file_readline）、cpp-final:src/lower/gen_for.cpp 的
# container_elem_ty 原生类元素、cpp-final:src/lower/gen_for.cpp 的 tuple[T, ...] 变长 tuple、
# cpp-final:src/lower/expr_convert.cpp lower_joined 的 Convert 分支（Path→pa_path_str、
# list/dict→pa_repr_any、set→pa_repr_set、bytes→pa_repr_bytes）。
#
# 口径要点：
#   * parser 的 quote_bytes 把 128..255 的字节编码成 chr(57344+o)；本段按字节列表
#     还原并用 bytes(列表).decode() 构造**字节直通串**（pa 的 str 允许非 UTF-8 原始
#     字节；写文件/encode() 都按字节口径，asm 侧 u_utf8 也改为 encode 口径）。
#   * IR string 池的 (pub N)：bytes 项 = 字节数（len_bytes），str 项 = 码点数。
#   * for 文件对象：读一行 → len == 0 结束；行值按循环目标 normal assign（堆值
#     retain 口径与普通 str 循环变量一致）。


def b05_raw_str(vals: list[int]) -> str:
    # 字节列表 -> 字节直通串（pa bytes.decode 不校验 UTF-8，原样返回字节内容）。
    bv: bytes = bytes(vals)
    return bv.decode()


def b05_bytes_inner_vals(inner: str) -> list[int]:
    # parser quote_bytes 的逆变换：ASCII 原样、PUA chr(57344+o) -> 字节 o、
    # 转义 \\ \" \n \t 还原（其余形态仍 fail-closed）。
    vals: list[int] = []
    i: int = 0
    while i < len(inner):
        c: str = inner[i]
        o: int = ord(c)
        if o >= 57344 and o < 57600:
            vals.append(o - 57344)
            i += 1
            continue
        if o >= 128:
            unsup("non-ascii bytes literal")
        if c == chr(92) and i + 1 < len(inner):
            nx: str = inner[i + 1]
            if nx == chr(92):
                vals.append(92)
            elif nx == chr(34):
                vals.append(34)
            elif nx == "n":
                vals.append(10)
            elif nx == "t":
                vals.append(9)
            else:
                unsup("unsupported escape in bytes literal")
            i += 2
            continue
        vals.append(o)
        i += 1
    return vals


def bytes_inner_raw(inner: str) -> str:
    # bytes 字面量的 IR 池内容：原始字节（非 UTF-8 也原样保留）。
    return b05_raw_str(b05_bytes_inner_vals(inner))


def quote_pool_str(s: str) -> str:
    # IR string 池项的 Constant::quote（cpp-final:src/common/ast.h）：只转义 \" \\ \n \t，
    # 其余字节原样 —— 按**字节**口径输出（正常 UTF-8 串与 bytes 原始字节同路径）。
    bv: bytes = s.encode()
    vals: list[int] = []
    vals.append(34)
    i: int = 0
    while i < len(bv):
        c: int = bv[i]
        if c == 34:
            vals.append(92)
            vals.append(34)
        elif c == 92:
            vals.append(92)
            vals.append(92)
        elif c == 10:
            vals.append(92)
            vals.append(110)
        elif c == 9:
            vals.append(92)
            vals.append(116)
        else:
            vals.append(c)
        i += 1
    vals.append(34)
    return b05_raw_str(vals)


def pool_pub_len(m: IrMod, i: int) -> int:
    # IR (pub N)：stage0 IRStringLit——bytes 项 = s.size()（字节数）；
    # str 项 = count_cp（码点数）。
    s: str = m.strings[i]
    if m.str_bytes[i] == 1:
        return len_bytes(s)
    return len(s)


def tuple_iter_elem_ty(ity: str) -> str:
    # for 迭代的 tuple 元素类型：同构定长 tuple 或 tuple[T, ...] 变长形态；
    # 异构定长 tuple stage0 推 unknown（本子集不建模）→ 返回 "" 由调用方 fail-closed。
    ets: list[str] = tuple_elem_tys(ity)
    if not ets:
        return ""
    if len(ets) == 2 and ets[1] == "...":
        return ets[0]
    ety: str = ets[0]
    i: int = 1
    while i < len(ets):
        if ets[i] != ety:
            return ""
        i += 1
    return ety


def container_elem_ty2(ty: str) -> str:
    # container_elem_ty 的原生类扩展：list[pathlib.Path] 等（stage0 container_elem_ty
    # 的 native class 元素分支；迭代/下标元素域是原生类堆对象）。
    et: str = container_elem_ty(ty)
    if et != "":
        return et
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = list_inner_ty(ty)
        if natcls_is_ty(inner) or inner == "pathlib.Path" or ty_opt_inner(inner) != "":
            return inner
    return ""


def gen_for_file(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # stage0 cpp-final:src/lower/stmt_with.cpp::lower_for_file：文件对象 for 迭代。
    #   seq = expr(iter)；temp_slot(file) 存 seq（堆槽 retain 口径）→ rc_mark；
    #   check: cleanup(mark) → readline(f,-1)+push_temp → len==0 分支 end/body；
    #   body: assign_to(target, line, str) + body + jump check；
    #   orelse/end 各 cleanup(mark)（orelse==end 时 end 两条）。
    seq: int = gen_expr(m, f, env, iter_n)
    ms: int = fn_slot_new(f, IR_FILE)
    store_tmp_slot(m, f, ms, seq, IR_FILE)
    check: int = fn_new_block(f, "for.file.check")
    body: int = fn_new_block(f, "for.file.body")
    end: int = fn_new_block(f, "for.end")
    og: list[Node] = maybe_grp(n, "orelse:")
    orelse: int = end
    if og:
        orelse = fn_new_block(f, "for.else")
    loop_mark: list[int] = coro_loop_mark_emit(m, f)
    pushes_before: int = f.rc_pushes
    e_jump(m, f, check)
    fn_switch(f, check)
    coro_loop_clean(m, f, loop_mark)
    m.cur_line = n.line
    fv: int = e_load_slot(m, f, ms, IR_FILE)
    n1: int = e_const_int(m, f, -1)
    line: int = e_call_rt(m, f, "pa_file_readline", IR_STR, [fv, n1])
    rc_temp_push_borrowed(m, f, line)
    ln: int = e_len(m, f, line)
    zero: int = e_const_int(m, f, 0)
    empty: int = e_cmp(m, f, "eq", ln, zero)
    e_branch(m, f, empty, orelse, body)
    fn_switch(f, body)
    f.loops_end.append(end)
    f.loops_cont.append(check)
    f.loops_ck.append(len(f.cleanups))
    gen_assign_to(m, f, env, tg, line, IR_STR)
    for_target_set_env(m, f, env, tg, IR_STR, 0)
    gen_stmts(m, f, env, grp(n, "body:"))
    f.loops_end.pop()
    f.loops_cont.pop()
    f.loops_ck.pop()
    if not fn_term(f):
        e_jump(m, f, check)
    fn_switch(f, orelse)
    coro_loop_clean(m, f, loop_mark)
    if og:
        gen_stmts(m, f, env, og)
        if not fn_term(f):
            e_jump(m, f, end)
    fn_switch(f, end)
    coro_loop_clean(m, f, loop_mark)
    old_f: int = e_load_slot(m, f, ms, IR_FILE)
    e_store_slot(m, f, ms, e_const_int(m, f, 0))
    rc_dec(m, f, old_f)
    coro_loop_done(m, f, loop_mark, pushes_before)


def fmt_conv_fn(vty: str) -> str:
    # stage0 cpp-final:src/lower/expr_convert.cpp lower_joined 的 Convert 分支：先转 str 再
    # pa_fmt_str 的形态（Path→path_str；list/dict/tuple→repr_any；set→repr_set；
    # bytes→repr_bytes）。"" = 无需转换（直接按标量 fmt 函数）。
    if vty == "complex":
        return "pa_complex_str"
    if vty == "pathlib.Path":
        return "pa_path_str"
    if vty == "bytes":
        return "pa_repr_bytes"
    if ty_is_set_ty(vty):
        return "pa_repr_set"
    if ty_is_list_ty(vty) == 1 or ty_is_dict_ty(vty) or ty_is_tuple_ty(vty) == 1:
        return "pa_repr_any"
    return ""
