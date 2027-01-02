# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def flat_exception_type(scope_ctx: PyImportContext, name: str) -> bool:
    if is_exc_name(name):
        return True
    ci: int = cls_find(scope_ctx, name)
    if ci >= 0 and scope_ctx.registry.items[ci].is_exc == 1 and scope_ctx.registry.items[ci].rich == 0:
        return True
    return False


class ConstructorTarget:
    def __init__(self, kind: str, result: str, index: int) -> None:
        self.kind: str = kind
        self.result: str = result
        self.index: int = index


NO_CONSTRUCTOR: ConstructorTarget = ConstructorTarget("", "", -1)


def constructor_target(scope_ctx: PyImportContext, name: str, value_ty: str) -> ConstructorTarget:
    # A declared class and a value of type[C] have different dispatch rules.
    # Keep imported aliases and classmethod receivers in their earlier adapters.
    direct: int = cls_find(scope_ctx, name)
    if direct >= 0:
        if scope_ctx.registry.items[direct].is_enum == 1:
            return ConstructorTarget("enum", name, direct)
        return ConstructorTarget("class", name, direct)
    if len(value_ty) <= 6 or not value_ty.startswith("type[") or not value_ty.endswith("]"):
        return NO_CONSTRUCTOR
    inner: str = value_ty[5:len(value_ty) - 1]
    if flat_exception_type(scope_ctx, inner):
        return ConstructorTarget("exception", inner, -1)
    imported: int = pymodcls_by_ty(scope_ctx, inner)
    if imported >= 0:
        return ConstructorTarget("import", inner, imported)
    local: int = cls_find(scope_ctx, inner)
    if local >= 0:
        return ConstructorTarget("class", inner, local)
    # Inference may see a forward type before there is a usable layout.
    return ConstructorTarget("unresolved", inner, -1)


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

