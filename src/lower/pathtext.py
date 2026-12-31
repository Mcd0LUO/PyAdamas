# pathlib.Path text I/O lowering (encoding/errors keywords and positional forms).

def natcls_path_read_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if args:
        unsup("Path.read_text() takes keyword arguments only")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    enc: int = e_const_int(m, f, 0)
    errs: int = e_const_int(m, f, 0)
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            if kn not in ("encoding", "errors"):
                unsup("Path.read_text() keyword " + kn)
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.read_text() keyword form")
            kvt: str = expr_type(m, env, kvn[0])
            if kvt == IR_NONE:
                gen_expr(m, f, env, kvn[0])
            else:
                kvv: int = gen_expr(m, f, env, kvn[0])
                kvv = coerce(m, f, kvv, kvt, IR_STR)
                if kn == "encoding":
                    enc = kvv
                else:
                    errs = kvv
        ig += 1
    v: int = e_call_rt(m, f, "pa_path_read_text", IR_STR, [recv, enc, errs])
    rc_temp_push_borrowed(m, f, v)
    return v


def natcls_path_write_text(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) < 1 or len(args) > 3:
        unsup("Path.write_text() needs 1 to 3 positional arguments")
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    aty: str = expr_type(m, env, args[0])
    av: int = gen_expr(m, f, env, args[0])
    av = coerce(m, f, av, aty, IR_STR)
    enc: int = e_const_int(m, f, 0)
    errs: int = e_const_int(m, f, 0)
    has_enc: int = 0
    has_errs: int = 0
    i: int = 1
    while i < len(args):
        kat: str = expr_type(m, env, args[i])
        if kat == IR_NONE:
            gen_expr(m, f, env, args[i])
            kav: int = 0
        else:
            kav = gen_expr(m, f, env, args[i])
            kav = coerce(m, f, kav, kat, IR_STR)
        if i == 1:
            enc = kav
            has_enc = 1
        else:
            errs = kav
            has_errs = 1
        i += 1
    ig: int = 0
    while ig < len(n.groups):
        gl: str = n.groups[ig].label
        if gl.startswith("keyword ") and gl != "args:":
            kn: str = gl[8:len(gl) - 1]
            kvn: list[Node] = n.groups[ig].kids
            if len(kvn) != 1:
                unsup("Path.write_text() keyword form")
            if kn != "encoding" and kn != "errors":
                unsup("Path.write_text() keyword " + kn)
            kat2: str = expr_type(m, env, kvn[0])
            if kat2 == IR_NONE:
                gen_expr(m, f, env, kvn[0])
                kav2: int = 0
            else:
                kav2 = gen_expr(m, f, env, kvn[0])
                kav2 = coerce(m, f, kav2, kat2, IR_STR)
            if kn == "encoding":
                if has_enc != 0:
                    unsup("Path.write_text() multiple values for 'encoding'")
                enc = kav2
                has_enc = 1
            else:
                if has_errs != 0:
                    unsup("Path.write_text() multiple values for 'errors'")
                errs = kav2
                has_errs = 1
        ig += 1
    return e_call_rt(m, f, "pa_path_write_text", IR_INT, [recv, av, enc, errs])
