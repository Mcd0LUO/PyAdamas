# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Byte constants enter the pool as raw bytes; public length is the byte count. File iteration
# distinguishes EOF via readline. Formatting picks per-type runtime conversions for Path,
# containers, and bytes.
#
# Key points:
#   * parser quote_bytes encodes bytes 128..255 as chr(57344+o); restore them from the byte list
#     to bytes and pass through an object(unknown) slot as a raw-byte string (pa str allows
#     non-UTF-8 raw bytes; file writes/encode() are byte-based, asm u_utf8 uses encode too).
#   * IR string pool (pub N): bytes entry = byte count (len_bytes), str entry = codepoint count.
#   * for over a file object: read a line, stop at len == 0; the line assigns to the loop target
#     normally (heap retain matches an ordinary str loop variable).


def b05_raw_str(vals: list[int]) -> str:
    # Byte list -> raw-byte string: bytes and str share the PYADAMAS_RC_STR pointer; passing the
    # machine word through an object(unknown) slot keeps the raw data bytes without strict UTF-8
    # bytes.decode. CPython host exec lacks the cast_big builtin, so on NameError fall back to strict
    # UTF-8 decoding (non-UTF-8 bytes still raise UnicodeDecodeError and go to cpyskip).
    bv: bytes = bytes(vals)
    try:
        cast_big(0)
    except NameError:
        return bv.decode()
    u: object = bv
    return u


def b05_bytes_inner_vals(inner: str) -> list[int]:
    # Inverse of parser quote_bytes: ASCII as-is, PUA chr(57344+o) -> byte o, and escapes
    # \\ \" \n \t restored (other forms remain fail-closed).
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
    # IR pool content for bytes literals: raw bytes (non-UTF-8 preserved).
    return b05_raw_str(b05_bytes_inner_vals(inner))


def quote_pool_str(s: str) -> str:
    # Constant::quote for IR string pool entries: escape only \" \\ \n \t, leave other bytes as-is
    # (byte-based output; normal UTF-8 strings and raw bytes share this path).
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
    # IR (pub N): bytes entry = s.size() (byte count); str entry = count_cp (codepoint count).
    s: str = m.strings[i]
    if m.str_bytes[i] == 1:
        return len_bytes(s)
    return len(s)


def tuple_iter_elem_ty(scope_ctx: PyImportContext, ity: str) -> str:
    # Tuple element type for for-iteration: homogeneous fixed tuple or variadic tuple[T, ...];
    # heterogeneous tuples are boxed by position via tuple_dynamic_get.
    ets: list[str] = scope_ctx.semantic.types.tuple_elements(ity)
    if not ets:
        return "unknown"
    if len(ets) == 2 and ets[1] == "...":
        return ets[0]
    ety: str = ets[0]
    i: int = 1
    while i < len(ets):
        if ets[i] != ety:
            return "unknown"
        i += 1
    return ety


def container_elem_ty2(imports_ctx: PyImportContext, ty: str) -> str:
    # Native class extension of container_elem_ty: list[pathlib.Path] etc. (native class element
    # branch; iteration/index element domain is native class heap objects).
    et: str = container_elem_ty(imports_ctx, ty)
    if et != "":
        return et
    if ty_is_list_ty(ty) == 1 and len(ty) > 6:
        inner: str = imports_ctx.semantic.types.list_element(ty)
        if natcls_is_ty(inner) or inner == "pathlib.Path" or ty_opt_inner(inner) != "":
            return inner
    return ""


def gen_for_file(m: IrMod, f: IrFn, env: Env, n: Node, tg: Node, iter_n: Node) -> None:
    # for-iteration over a file object.
    #   seq = expr(iter); store seq in temp_slot(file) (heap slot retain) -> rc_mark;
    #   check: cleanup(mark) -> readline(f,-1)+push_temp -> len==0 branches to end/body;
    #   body: assign_to(target, line, str) + body + jump check;
    #   orelse/end each cleanup(mark) (two at end when orelse == end).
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
    # lower_joined Convert branch: convert to str then pa_fmt_str (Path -> path_str;
    # list/dict/tuple -> repr_any; set -> repr_set; bytes -> repr_bytes).
    # "" = no conversion needed (use the scalar fmt function directly).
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
