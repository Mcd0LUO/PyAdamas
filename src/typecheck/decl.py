# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：tc_decl.py —— Checker 类（方法包装到顶层函数）。
# 顺序契约：typecheck.py → tc_helpers.py → tc_decl.py → tc_stmt.py → tc_expr.py → tc_methods.py → tc_main.py
# ── R43-SPLIT-HEADER 结束 ──
class Checker:
    path: str
    err_seen: int
    err_line: int
    err_msg: str
    scopes: list[list[Var]]
    funcs: list[FuncSig]
    class_names: list[str]
    star_import: int
    loop_depth: int
    in_function: int
    lenient_undef: int
    cur_line: int
    cur_sig: FuncSig
    has_cur_sig: int
    builtins: list[str]
    specials: list[str]
    block_dels: list[list[Var]]
    cur_async: int
    classes: list[ClassInfo]
    structs: list[StructInfo]
    struct_names: list[str]
    lenient_attr: int
    lenient_none: int
    narrow_stack: list[NarrowSave]
    cmod_mods: list[str]
    cmod_funcs: list[list[CFuncInfo]]
    def __init__(self, path: str) -> None:
        _Checker___init__(self, path)

    def fail(self, line: int, msg: str) -> None:
        _Checker_fail(self, line, msg)

    def cur_scope(self) -> list[Var]:
        return _Checker_cur_scope(self)

    def find_in(self, sc: list[Var], name: str) -> Var:
        return _Checker_find_in(self, sc, name)

    def find_var(self, name: str) -> Var:
        return _Checker_find_var(self, name)

    def bind_scope(self, name: str, ty: Ty) -> None:
        _Checker_bind_scope(self, name, ty)

    def bind_param(self, name: str, ty: Ty) -> None:
        _Checker_bind_param(self, name, ty)

    def check_block(self, stmts: list[Node]) -> None:
        _Checker_check_block(self, stmts)

    def find_func(self, name: str) -> FuncSig:
        return _Checker_find_func(self, name)

    def check_module(self, mod: Node) -> None:
        _Checker_check_module(self, mod)

    def collect_module(self, stmts: list[Node]) -> None:
        _Checker_collect_module(self, stmts)

    def register_import(self, st: Node) -> None:
        _Checker_register_import(self, st)

    def src_dir(self) -> str:
        return _Checker_src_dir(self)

    def find_cfunc(self, modname: str, name: str) -> CFuncInfo:
        return _Checker_find_cfunc(self, modname, name)

    def cmod_has_func(self, modname: str, name: str) -> bool:
        return _Checker_cmod_has_func(self, modname, name)

    def c_type_name(self, nm: str, cnames: list[str], copaque: list[int]) -> Ty:
        return _Checker_c_type_name(self, nm, cnames, copaque)

    def c_ann_ty(self, n: Node, cnames: list[str], copaque: list[int]) -> Ty:
        return _Checker_c_ann_ty(self, n, cnames, copaque)

    def c_parse_sig(self, st: Node, cnames: list[str], copaque: list[int]) -> FuncSig:
        return _Checker_c_parse_sig(self, st, cnames, copaque)

    def load_cmod(self, modname: str, line: int) -> None:
        _Checker_load_cmod(self, modname, line)

    def c_scalar_kind(self, k: str) -> str:
        return _Checker_c_scalar_kind(self, k)

    def c_kind_width(self, k: str) -> int:
        return _Checker_c_kind_width(self, k)

    def check_c_arg(self, pname: str, pt: Ty, at: Ty, line: int) -> None:
        _Checker_check_c_arg(self, pname, pt, at, line)

    def check_module_call(self, modname: str, name: str, arg_tys: list[Ty], line: int) -> Ty:
        return _Checker_check_module_call(self, modname, name, arg_tys, line)

    def check_cmod_call(self, modname: str, name: str, arg_tys: list[Ty], nkw: int, line: int) -> Ty:
        return _Checker_check_cmod_call(self, modname, name, arg_tys, nkw, line)

    def find_class(self, name: str) -> ClassInfo:
        return _Checker_find_class(self, name)

    def find_struct(self, name: str) -> StructInfo:
        return _Checker_find_struct(self, name)

    def class_has_field(self, ci: ClassInfo, name: str) -> bool:
        return _Checker_class_has_field(self, ci, name)

    def class_field(self, ci: ClassInfo, name: str) -> FieldInfo:
        return _Checker_class_field(self, ci, name)

    def class_has_method(self, ci: ClassInfo, name: str) -> bool:
        return _Checker_class_has_method(self, ci, name)

    def class_method(self, ci: ClassInfo, name: str) -> MethodInfo:
        return _Checker_class_method(self, ci, name)

    def class_has_attr(self, ci: ClassInfo, name: str) -> bool:
        return _Checker_class_has_attr(self, ci, name)

    def struct_has_field(self, si: StructInfo, name: str) -> bool:
        return _Checker_struct_has_field(self, si, name)

    def build_types(self, stmts: list[Node]) -> None:
        _Checker_build_types(self, stmts)

    def merge_class(self, ci: ClassInfo, depth: int) -> None:
        _Checker_merge_class(self, ci, depth)

    def collect_class(self, st: Node) -> None:
        _Checker_collect_class(self, st)

    def scan_self_writes(self, ci: ClassInfo, n: Node) -> None:
        _Checker_scan_self_writes(self, ci, n)

    def collect_self_attrs(self, ci: ClassInfo, t: Node) -> None:
        _Checker_collect_self_attrs(self, ci, t)

    def collect_struct(self, st: Node) -> None:
        _Checker_collect_struct(self, st)

    def conv_ann(self, n: Node) -> Ty:
        return _Checker_conv_ann(self, n)

    def fix_union_ann(self, n: Node, out: list[Ty]) -> None:
        _Checker_fix_union_ann(self, n, out)

    def fix_ann(self, t: Ty, n: Node) -> Ty:
        return _Checker_fix_ann(self, t, n)

    def scan_globals(self, stmts: list[Node]) -> None:
        _Checker_scan_globals(self, stmts)

    def collect_targets(self, stmts: list[Node]) -> None:
        _Checker_collect_targets(self, stmts)

    def scan_walrus(self, n: Node) -> None:
        _Checker_scan_walrus(self, n)

    def target_names(self, n: Node, out: list[str]) -> None:
        _Checker_target_names(self, n, out)

    def parse_sig(self, st: Node) -> FuncSig:
        return _Checker_parse_sig(self, st)

    def check_match(self, st: Node) -> None:
        _Checker_check_match(self, st)

    def check_pat(self, p: Pat, line: int) -> None:
        _Checker_check_pat(self, p, line)

    def check_class_pat(self, p: Pat, line: int) -> None:
        _Checker_check_class_pat(self, p, line)

    def check_method_default_use(self, m: MethodInfo, msig: FuncSig, arg_tys: list[Ty], nkw: int, line: int) -> None:
        _Checker_check_method_default_use(self, m, msig, arg_tys, nkw, line)

    def check_method_float_defaults(self, m: MethodInfo, line: int) -> None:
        _Checker_check_method_float_defaults(self, m, line)

    def class_is_sub(self, child: str, base: str) -> bool:
        return _Checker_class_is_sub(self, child, base)

    def sig_slots_diff(self, a: FuncSig, b: FuncSig) -> bool:
        return _Checker_sig_slots_diff(self, a, b)

    def infer_untyped(self, stmts: list[Node]) -> None:
        _Checker_infer_untyped(self, stmts)

    def infer_collect_fn(self, st: Node) -> UntypedFn:
        return _Checker_infer_collect_fn(self, st)

    def infer_walk_node(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        _Checker_infer_walk_node(self, n, line, fns)

    def infer_process_call(self, n: Node, line: int, fns: list[UntypedFn]) -> None:
        _Checker_infer_process_call(self, n, line, fns)

    def infer_apply(self, p: InferredParam, ev: Ty, is_def: int, fname: str, line: int) -> None:
        _Checker_infer_apply(self, p, ev, is_def, fname, line)

    def infer_param_ty(self, p: InferredParam) -> Ty:
        return _Checker_infer_param_ty(self, p)

    def infer_ret_types(self, fns: list[UntypedFn]) -> None:
        _Checker_infer_ret_types(self, fns)

    def infer_body_ret(self, body: list[Node], names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        return _Checker_infer_body_ret(self, body, names, tys, fns)

    def infer_collect_rets(self, n: Node, out: list[Node]) -> None:
        _Checker_infer_collect_rets(self, n, out)

    def infer_expr(self, n: Node, names: list[str], tys: list[Ty], fns: list[UntypedFn]) -> Ty:
        return _Checker_infer_expr(self, n, names, tys, fns)

    def check_stmts(self, stmts: list[Node]) -> None:
        _Checker_check_stmts(self, stmts)

    def check_stmt(self, st: Node) -> None:
        _Checker_check_stmt(self, st)

    def bind_target(self, n: Node, ty: Ty) -> None:
        _Checker_bind_target(self, n, ty)

    def check_labeled_stmt(self, st: Node) -> None:
        _Checker_check_labeled_stmt(self, st)

    def check_annassign(self, st: Node) -> None:
        _Checker_check_annassign(self, st)

    def check_container_lit(self, annty: Ty, val: Node, line: int) -> None:
        # 注解为定宽整数元素的容器 + 字面量容器：逐元素做区间检查。
        _Checker_check_container_lit(self, annty, val, line)

    def check_assign_target(self, t: Node, vty: Ty) -> None:
        _Checker_check_assign_target(self, t, vty)

    def assign_name(self, name: str, vty: Ty) -> None:
        _Checker_assign_name(self, name, vty)

    def subscript_assign(self, t: Node, vty: Ty) -> None:
        _Checker_subscript_assign(self, t, vty)

    def check_augassign(self, st: Node) -> None:
        _Checker_check_augassign(self, st)

    def check_delete_target(self, t: Node) -> None:
        _Checker_check_delete_target(self, t)

    def check_return(self, st: Node) -> None:
        _Checker_check_return(self, st)

    def literal_ty(self, inner: str, marks: list[str]) -> Ty:
        return _Checker_literal_ty(self, inner, marks)

    def expr_ty(self, n: Node) -> Ty:
        return _Checker_expr_ty(self, n)

    def union_maybe_none(self, t: Ty, line: int) -> None:
        _Checker_union_maybe_none(self, t, line)

    def base_ty_quiet(self, n: Node) -> Ty:
        return _Checker_base_ty_quiet(self, n)

    def attr_expr_ty(self, n: Node) -> Ty:
        return _Checker_attr_expr_ty(self, n)

    def attr_ty(self, bty: Ty, name: str, line: int) -> Ty:
        return _Checker_attr_ty(self, bty, name, line)

    def strip_self_sig(self, sig: FuncSig) -> FuncSig:
        return _Checker_strip_self_sig(self, sig)

    def class_ctor_ty(self, cname: str, arg_tys: list[Ty], kw_names: list[str], kw_tys: list[Ty], line: int) -> Ty:
        return _Checker_class_ctor_ty(self, cname, arg_tys, kw_names, kw_tys, line)

    def struct_ctor_ty(self, sname: str, arg_tys: list[Ty], line: int) -> Ty:
        return _Checker_struct_ctor_ty(self, sname, arg_tys, line)

    def save_narrow(self, v: Var) -> None:
        _Checker_save_narrow(self, v)

    def restore_narrow(self, mark: int) -> None:
        _Checker_restore_narrow(self, mark)

    def narrow_apply(self, name: str, pos: int) -> None:
        _Checker_narrow_apply(self, name, pos)

    def narrow_target(self, cond: Node) -> str:
        return _Checker_narrow_target(self, cond)

    def narrow_cond(self, cond: Node, truth: int) -> None:
        _Checker_narrow_cond(self, cond, truth)

    def record_merge(self, names: list[str], tys: list[Ty], name: str, ty: Ty) -> None:
        _Checker_record_merge(self, names, tys, name, ty)

    def exec_if(self, st: Node, conds: list[Node], bodies: list[list[Node]], orelse: list[Node]) -> None:
        _Checker_exec_if(self, st, conds, bodies, orelse)

    def name_ty(self, name: str, line: int) -> Ty:
        return _Checker_name_ty(self, name, line)

    def join_list(self, ts: list[Ty]) -> Ty:
        return _Checker_join_list(self, ts)

    def unary_ty(self, op: str, t: Ty, line: int) -> Ty:
        return _Checker_unary_ty(self, op, t, line)

    def binop_ty(self, op: str, l: Ty, r: Ty, line: int) -> Ty:
        return _Checker_binop_ty(self, op, l, r, line)

    def orderable(self, a: Ty, b: Ty) -> bool:
        return _Checker_orderable(self, a, b)

    def compare_ty(self, n: Node) -> Ty:
        return _Checker_compare_ty(self, n)

    def subscript_ty(self, n: Node) -> Ty:
        return _Checker_subscript_ty(self, n)

    def is_slice_node(self, n: Node) -> bool:
        return _Checker_is_slice_node(self, n)

    def iter_elem(self, t: Ty, line: int) -> Ty:
        return _Checker_iter_elem(self, t, line)

    def call_ty(self, n: Node) -> Ty:
        return _Checker_call_ty(self, n)

    def check_call_sig(self, sig: FuncSig, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int) -> None:
        _Checker_check_call_sig(self, sig, fname, arg_tys, arg_nodes, kw_names, kw_tys, line)

    def method_ty(self, bty: Ty, name: str, arg_tys: list[Ty], nkw: int, line: int) -> Ty:
        return _Checker_method_ty(self, bty, name, arg_tys, nkw, line)

    def builtin_ty(self, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int) -> Ty:
        return _Checker_builtin_ty(self, fname, arg_tys, arg_nodes, kw_names, kw_tys, line)

    def has_break(self, st: Node) -> bool:
        return _Checker_has_break(self, st)

    def has_yield(self, st: Node) -> bool:
        return _Checker_has_yield(self, st)

    def terminates(self, st: Node) -> int:
        return _Checker_terminates(self, st)

    def check_funcdef(self, st: Node) -> None:
        _Checker_check_funcdef(self, st)

    def check_classdef(self, st: Node) -> None:
        _Checker_check_classdef(self, st)

    def check_class_body_order(self, body: list[Node]) -> None:
        _Checker_check_class_body_order(self, body)

    def check_order_names(self, n: Node, local: list[str], line: int) -> None:
        _Checker_check_order_names(self, n, local, line)

    def check_dunder_returns(self, body: list[Node]) -> None:
        _Checker_check_dunder_returns(self, body)

    def scan_return_node(self, n: Node, want: str, dline: int) -> None:
        _Checker_scan_return_node(self, n, want, dline)

    def has_yield_in(self, stmts: list[Node]) -> bool:
        return _Checker_has_yield_in(self, stmts)

