# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# A plan is semantic data, not an IR function. No register or slot numbers
# are allocated here. Capture entries acquire physical slots only on emission.
class BodyPlan:
    def __init__(self, facts: FunctionFacts, params: list[str], captures: list[ClosureEntry]) -> None:
        self.facts: FunctionFacts = facts
        self.pnames: list[str] = params[:]
        self.captures: list[ClosureEntry] = copy_body_entries(captures)
        self.cells: list[ClosureEntry] = []
        self.checked_cells: list[str] = []
        self.child_caps: list[ChildCaps] = []
        self.order: list[str] = []
        self.return_type: str = ""
        self.receiver: str = ""
        self.factory: str = ""
        self.scope: PyImportScope = PyImportScope()


def analyze_body(m: IrMod, node: Node, plan: BodyPlan, pt: list[str],
                 suspended: bool, method: bool) -> None:
    body: list[Node] = grp(node, "body:")
    pn: list[str] = plan.pnames
    env: Env = Env()
    if suspended and pt:
        plan.receiver = pt[0]
    if method and not suspended and pn and is_class_factory_method(node) == 1:
        plan.factory = pn[0]
    env.receiver_type = plan.receiver
    env.class_receiver = plan.factory
    for i, param in enumerate(pn):
        env.set(param, pt[i])
        env_ann_add(env, param)
    for cap in plan.captures:
        env.set(cap.name, cap.ty)
    hn: list[str] = []
    hoist_collect(body, hn)
    hn = local_without_nonlocals(body, hn)
    globals0: list[str] = []
    collect_global_names(body, globals0)
    env.declared_globals = globals0
    if globals0:
        local_names: list[str] = []
        for candidate in hn:
            if candidate not in globals0:
                local_names.append(candidate)
        hn = local_names
    # Suspendable functions refine their initial container evidence in the
    # enclosing scope. Statement inference always uses the function scope.
    if suspended:
        refine_empty_locals(m, env, body, globals0)
    py_scope_enter(m.imports, pn, body)
    plan.scope = py_scope_current(m.imports)
    if not suspended:
        refine_empty_locals(m, env, body, globals0)
    infer_stmts(m, env, body)
    hoist_handler_cells(m, body, hn, env)
    # A global first assigned in a function is visible to later bodies,
    # even though no instruction for that function has been emitted yet.
    for global_nm in globals0:
        if gfind(m, global_nm) < 0 and env.find(global_nm) >= 0:
            ty: str = env.get(global_nm)
            if ty != "" and ty != IR_NONE:
                gadd(m, global_nm, ty)
    names: list[str] = names_all_of(pn, hn)
    compute_child_caps(m, env, names, body, plan)
    plan.order = um_order(names)
    plan.facts.freeze(env.names, env.tys, env.ann, globals0)
    # Child defaults and imports must see the parent scope. Never key by
    # spelling alone: separate factories may define identically named children.
    if plan.child_caps:
        children: list[Node] = []
        child_defs(body, children)
        for j, child in enumerate(children):
            fi: int = inf_fn_find_node(m, child)
            while fi > 0 and fi <= len(m.fn_nodes) and m.fn_nodes[fi - 1] is not child:
                fi += 1
            if fi > 0 and fi <= len(m.fn_nodes):
                analyze_function(m, fi, plan.child_caps[j].entries)
    py_scope_leave(m.imports)


def analyze_function(m: IrMod, fi: int, caps: list[ClosureEntry]) -> None:
    index: int = fi - 1
    node: Node = m.fn_nodes[index]
    info: FunctionInfo = m.fn_info[index]
    suspended: bool = m.fn_async[index] != 0
    pn: list[str] = abi_param_names(node)
    plan: BodyPlan = BodyPlan(info.locals, pn, caps)
    plan.return_type = info.abi_return
    m.body_plans[fi] = plan
    analyze_body(m, node, plan, info.params, suspended, False)


def analyze_bodies(m: IrMod) -> None:
    # Positive keys are one-based function bindings. Negative keys name
    # classes; each method has a separate plan, including aliased methods.
    for root in m.body_roots:
        if root > 0:
            analyze_function(m, root, [])
        else:
            owner: Cls = m.imports.registry.items[-root - 1]
            if owner.is_exc == 0 or owner.rich == 1:
                for j in range(owner.own_n):
                    if method_is_async(owner, j):
                        async_method_body_ok(m, owner, j)
                    suspended: bool = owner.method_flags[j].is_generator or method_is_async(owner, j)
                    facts: FunctionFacts = FunctionFacts(m.semantic.types)
                    plan: BodyPlan = BodyPlan(facts, owner.method_pnames[j], [])
                    plan.return_type = owner.method_rets[j]
                    if owner.methods[j] == "__iter__" and not suspended:
                        plan.return_type = cls_method_ret_inferred(owner, j)
                    plan.receiver = owner.name
                    owner.body_plans.append(plan)
                    analyze_body(m, owner.method_defs[j], plan, owner.method_ptys[j], suspended, True)


def copy_body_entries(entries: list[ClosureEntry]) -> list[ClosureEntry]:
    result: list[ClosureEntry] = []
    for entry in entries:
        result.append(ClosureEntry(entry.name, entry.ty, entry.annotated))
    return result


def body_import_scope(source: PyImportScope) -> PyImportScope:
    # Import emission updates the active module and allocates a function-local
    # tag slot. A dictionary copy alone would publish both back into the plan.
    scope: PyImportScope = PyImportScope()
    scope.wrappers = source.wrappers.copy()
    for name in source.symbols:
        symbol: PySymbolBinding = source.symbols[name]
        if symbol is PY_UNBOUND:
            scope.symbols[name] = PY_UNBOUND
        else:
            local: PySymbolBinding = PySymbolBinding(symbol.name, symbol.mod, symbol.member, symbol.kind, symbol.ty)
            local.native_qualifier = symbol.native_qualifier
            local.modules = symbol.modules[:]
            scope.symbols[name] = local
    return scope


def body_flow_view(plan: BodyPlan) -> Env:
    # Flow-sensitive changes (narrowing, except-as cleanup, match bindings)
    # are private to this emission and cannot overwrite the analysis snapshot.
    facts: FunctionFacts = plan.facts
    env: Env = Env()
    env.receiver_type = plan.receiver
    env.class_receiver = plan.factory
    env.ann = facts.annotations[:]
    env.declared_globals = facts.declared_globals[:]
    for i, name in enumerate(facts.names):
        env.set(name, facts.types.nodes[facts.type_ids[i]].text)
    return env


def bind_body_plan(m: IrMod, f: IrFn, plan: BodyPlan) -> Env:
    env: Env = body_flow_view(plan)
    m.imports.scopes.append(body_import_scope(plan.scope))
    f.pnames = plan.pnames[:]
    for child in plan.child_caps:
        f.child_caps.append(ChildCaps(child.name, copy_body_entries(child.entries)))
    f.checked_cells.extend(plan.checked_cells)
    f.cells.extend(copy_body_entries(plan.cells))
    prealloc_param_cells(f, plan.pnames)
    for local in plan.order:
        if local not in plan.pnames:
            alloc_local_slot(env, f, local)
    return env


def binary_type(imports_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    # Resolve after narrowing. Operand IDs, not a line number or bare name,
    # identify a decision. Earlier signature probes never populate this table.
    model: SemanticModel = imports_ctx.semantic
    if not model.signatures_ready:
        return resolve_binary_type(imports_ctx, op, lt, rt)
    key: str = op + ":" + str(model.types.intern(lt)) + ":" + str(model.types.intern(rt))
    cached: int = model.binary_results.get(key, -1)
    if cached >= 0:
        return model.types.nodes[cached].text
    result: str = resolve_binary_type(imports_ctx, op, lt, rt)
    model.binary_results[key] = model.types.intern(result)
    return result


def resolve_binary_type(imports_ctx: PyImportContext, op: str, lt: str, rt: str) -> str:
    if op == "+" and lt == IR_STR and is_exc_value_ty(imports_ctx, rt):
        return IR_STR
    if op == "+" and ((lt == IR_STR and rt == IR_STR) or (lt == "bytes" and rt == "bytes")):
        return lt
    # String formatting keeps the left type unless the right value domain is still unknown.
    if op == "%" and (lt == IR_STR or lt == "bytes"):
        if rt == "unknown" or rt == IR_NONE or rt == "":
            return "unknown"
        if len(rt) > 7 and rt[len(rt) - 7:len(rt)] == " | None":
            return "unknown"
        return lt
    nbp: str = natcls_binop_ret(op, lt, rt)
    if nbp != "":
        return nbp
    if op == "+" or op == "-":
        pt: str = ptr_arith_ty(op, lt, rt)
        if pt != "":
            return pt
    lts: str = ty_opt_strip(lt)  # Optional dispatches by inner type
    rts: str = ty_opt_strip(rt)
    sq: str = binop_seq_ty(imports_ctx, op, lts, rts)
    if sq != "":
        return sq
    if ty_is_set_ty(lts) and ty_is_set_ty(rts):
        # Set binary ops involving floats promote first, then hash.
        if op == "|" or op == "&" or op == "-" or op == "^":
            return set_pair_type(imports_ctx, lts, rts)
    if complex_pair(lts, rts) and (op == "+" or op == "-" or op == "*" or op == "/"):
        return "complex"
    if lts == "big" or rts == "big":
        if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
            if is_fp_ty_l(lts) or is_fp_ty_l(rts):
                unsup("bitwise op on float")
            return "big"
        return arith_ty(lts, rts, op)
    if is_num_ty(lts) == 0 or is_num_ty(rts) == 0:
        if lts == "unknown" or rts == "unknown":
            # Numeric domain unknown; gen_binop validates big-int bitwise availability.
            if (op == "+" or op == "-" or op == "*" or op == "/" or
                    op == "//" or op == "%" or any_big_binary_code(op) >= 0):
                return "unknown"
            unsup("binary op " + op + " on unknown")
        dr: str = dunder_binop_ret(imports_ctx, op, lts, rts)
        if dr != "":
            return dr
        # datetime/timedelta arithmetic result type.
        dar: str = natcls_dt_arith_ret(op, lts, rts)
        if dar != "":
            return dar
        unsup("binary op " + op + " on non-int")
    if op == "&" or op == "|" or op == "^" or op == "<<" or op == ">>":
        if is_fp_ty_l(lts) or is_fp_ty_l(rts):
            unsup("bitwise op on float")
        # Bitwise ops use integer promotion: & | ^ take the promoted width type;
        # << >> follow the left operand type (C rule).
        return arith_ty(lt, rt, op)
    # bool is a subtype of int: bin.add accepts bool vregs directly.
    return arith_ty(lts, rts, op)


# Statement exits: 1 reaches the next statement, 2 breaks the surrounding
# loop, 4 continues it. Return and raise never reach a successor.
def cov_flow_block(fn: Node, stmts: list[Node]) -> int:
    exits: int = 1
    for stmt in stmts:
        if (exits & 1) == 0:
            break
        exits = (exits & 6) | cov_flow_node(fn, stmt)
    return exits


# Pattern coverage bits: True, False, and all other values.
def cov_pattern_mask(p: MPat) -> int:
    if p.kind in ('wild', 'capture'):
        return 7
    if p.kind == 'class' and p.name == 'object' and not p.kids:
        return 7
    if p.kind == 'lit':
        if p.lit == 'True':
            return 1
        if p.lit == 'False':
            return 2
    mask: int = 0
    if p.kind in ('or', 'as'):
        for child in p.kids:
            mask = mask | cov_pattern_mask(child)
    return mask


def cov_match_flow(fn: Node, n: Node) -> int:
    # Only a bool subject is exhausted by the two singleton patterns.
    required: int = 7
    for arg in fn.args_info:
        if arg.ann.head == 'Name(bool)' and n.kids[0].head == 'Name(' + arg.name + ')':
            required = 3
    covered: int = 0
    exits: int = 0
    guard: int = 1
    for i, arm in enumerate(n.groups):
        exits = exits | cov_flow_block(fn, arm.kids)
        unconditional: bool = True
        if n.labels[i] == 'yes':
            unconditional = cov_const_truthy(n.kids[guard])
            guard += 1
        if unconditional:
            try:
                covered = covered | cov_pattern_mask(mt_parse_pattern(n.patterns[i]))
            except ValueError:
                # Let pattern lowering report the unsupported syntax.
                return exits & 6
            if (covered & required) == required:
                return exits
    return exits | 1


# -1 means empty, 1 means nonempty and 0 leaves both paths open.
def cov_iterations(n: Node) -> int:
    if n.kind == 'WHILE':
        if grp(n, 'cond:')[0].head in ('Constant(False)', 'Constant(None)', 'Constant(0)'):
            return -1
        return 0
    it: Node = grp(n, 'iter:')[0]
    if it.kind == 'SEQ' and it.head in ('List', 'Tuple'):
        if not it.kids:
            return -1
        for item in it.kids:
            if item.head != 'Starred':
                return 1
    if it.kind == 'CALL' and grp(it, 'func:')[0].head == 'Name(range)':
        args: list[Node] = maybe_grp(it, 'args:')
        if len(args) < 1 or len(args) > 3:
            return 0
        for arg in args:
            if is_const_int_node(arg) == 0 or arg.head == 'Constant(Ellipsis)':
                return 0
        start: int = 0
        stop: int = const_int_node(args[0])
        step: int = 1
        if len(args) > 1:
            start = stop
            stop = const_int_node(args[1])
        if len(args) == 3:
            step = const_int_node(args[2])
        if (step > 0 and start < stop) or (step < 0 and start > stop):
            return 1
        return -1
    return 0


def cov_flow_node(fn: Node, n: Node) -> int:
    k: str = n.kind
    if k == 'BIN' and n.head in ('Return', 'Raise'):
        return 0
    if k == 'LEAF':
        if n.head == 'Break':
            return 2
        if n.head == 'Continue':
            return 4
        return 1
    exits: int = 0
    if k == 'IF':
        always: bool = False
        never: bool = False
        for branch in n.groups:
            if branch.label == 'branch(test):':
                always = cov_const_truthy(branch.kids[0])
                never = branch.kids[0].head in ('Constant(False)', 'Constant(None)', 'Constant(0)')
            elif branch.label == 'body:' and not never:
                exits = exits | cov_flow_block(fn, branch.kids)
                if always:
                    return exits
        return exits | cov_flow_block(fn, maybe_grp(n, 'orelse:'))
    if k == 'MATCH':
        return cov_match_flow(fn, n)
    if k == 'WITH':
        return cov_flow_block(fn, maybe_grp(n, ''))
    if k in ('WHILE', 'FOR'):
        count: int = cov_iterations(n)
        if count < 0:
            return cov_flow_block(fn, maybe_grp(n, 'orelse:'))
        body: int = cov_flow_block(fn, grp(n, 'body:'))
        # A break bypasses else, whereas exhaustion includes zero iterations.
        if (body & 2) != 0:
            exits = 1
        if k == 'WHILE' and cov_const_truthy(grp(n, 'cond:')[0]):
            return exits
        if count > 0 and (body & 5) == 0:
            return exits
        return exits | cov_flow_block(fn, maybe_grp(n, 'orelse:'))
    if k == 'TRY':
        cleanup: int = cov_flow_block(fn, maybe_grp(n, 'finally:'))
        # An abrupt finally overrides every incoming exit, including break.
        if (cleanup & 1) == 0:
            return cleanup
        exits = cov_flow_block(fn, grp(n, 'body:'))
        if (exits & 1) != 0:
            exits = (exits & 6) | cov_flow_block(fn, n.elsebody)
        for handler in n.groups:
            if handler.label.startswith('except '):
                exits = exits | cov_flow_block(fn, handler.kids)
        return exits | (cleanup & 6)
    return 1
