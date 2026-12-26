# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def flat_exception_type(scope_ctx: PyImportContext, name: str) -> bool:
    if is_exc_name(name):
        return True
    ci: int = cls_find(scope_ctx, name)
    if ci >= 0 and scope_ctx.registry.items[ci].is_exc == 1 and scope_ctx.registry.items[ci].rich == 0:
        return True
    return False


def gen_input_call(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    if call_has_keywords(n) != 0:
        unsup("input() keyword arguments")
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) > 1:
        unsup("input() takes at most one argument")
    pv: int = 0
    if len(args) == 0:
        pv = e_const_str(m, f, intern_str(m, ""))
    else:
        at: str = expr_type(m, env, args[0])
        if at != IR_STR:
            unsup("input() prompt must be str, got " + at)
        pv = gen_expr(m, f, env, args[0])
    rv: int = e_call_rt(m, f, "pa_input", IR_STR, [pv])
    rc_temp_push_borrowed(m, f, rv)
    return rv


