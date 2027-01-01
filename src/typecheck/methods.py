# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def _Checker_check_return(self: Checker, st: Node) -> None:
    vty: Ty = t_unknown()
    if len(st.kids) > 0:
        if st.kids[0].kind == 'SEQ' and st.kids[0].head == 'Tuple':
            self.expr_ty(st.kids[0])
            vty = self.expr_ty(st.kids[0])
        else:
            vty = self.expr_ty(st.kids[0])
    else:
        vty = Ty('none')
    if self.has_cur_sig == 0:
        return
    sig: FuncSig = self.cur_sig
    if sig.has_ret == 1 and sig.ret.k != 'unknown' and sig.ret.k != 'none':
        if tc_assignable(self.classes, sig.ret, vty) == 0:
            self.fail(st.line, "function '" + sig.name + "' is declared to return '" + ty_name(sig.ret) + "', got '" + ty_name(vty) + "' (fixed-width needs an explicit cast)")
        # Float storage check: when a return annotation has bare container holes,
        # nested slots (depth > 0) cannot mix float and non-float values.
        if ty_has_hole(sig.ret) == 1 and vty.k != 'unknown' and vty.k != 'none':
            if ret_slot_mismatch(sig.ret, vty, 0) == 1:
                self.fail(st.line, "return of " + q(sig.name) + " has incompatible float storage: declared " + q(ty_name(sig.ret)) + ", got " + q(ty_name(vty)))



def _Checker_literal_ty(self: Checker, inner: str, marks: list[str]) -> Ty:
    if len(marks) > 0 and marks[0] == 'float':
        return Ty('float')
    if inner == 'True' or inner == 'False':
        return Ty('bool')
    if inner == 'None':
        return Ty('none')
    if inner == 'Ellipsis':
        return t_unknown()
    if inner.startswith('b' + chr(34)) or inner.startswith('b' + chr(39)):
        return Ty('bytes')
    if inner.startswith(chr(34)) or inner.startswith(chr(39)):
        return Ty('str')
    if inner.startswith('big '):
        # Decimal literals exceeding u64 are arbitrary-precision big constants.
        return Ty('big')
    if inner.endswith('u64'):
        # Literals exceeding int64 are kept as decimal digit strings with a u64 tag
        # for consumer sites (big/u64/fixed-width) to validate.
        if inner == 'u64':
            return t_unknown()
        digs: str = strip_zeros(inner[:len(inner) - 3])
        if cmp_dec(digs, '18446744073709551615') > 0:
            self.fail(self.cur_line, "integer literal too large for int64")
        it0: Ty = Ty('int')
        it0.is_lit = 1
        it0.lit_s = digs
        return it0
    if len(marks) > 0 and marks[0] == 'complex':
        return t_unknown()
    if inner.find('.') >= 0 or inner.find('e') >= 0 or inner.find('E') >= 0:
        return Ty('float')
    it: Ty = Ty('int')
    it.is_lit = 1
    ok: int = 0
    val: int = 0
    for cc in inner:
        if cc < '0' or cc > '9':
            ok = 0
            val = 0
            break
        val = val * 10 + ord(cc) - 48
        ok = 1
    if ok == 1 and (len(inner) <= 18 or cmp_dec(inner, '9223372036854775807') <= 0):
        it.lit = val
        it.lit_ok = 1
        return it
    if ok == 1:
        # Keep big integer literals as digit strings for context/range checking.
        if cmp_dec(inner, '18446744073709551615') > 0:
            self.fail(self.cur_line, "integer literal too large for int64")
        it.lit_s = strip_zeros(inner)
    return it

def _Checker_expr_ty(self: Checker, n: Node) -> Ty:
    k: str = n.kind
    if k == 'LEAF':
        h: str = n.head
        if h.startswith('Name('):
            return self.name_ty(harg(h), self.cur_line)
        if h.startswith('Constant('):
            return self.literal_ty(harg(h), n.labels)
        return t_unknown()
    if k == 'BIN':
        h2: str = n.head
        if h2.startswith('BinOp('):
            op: str = harg(h2)
            lt: Ty = t_unknown()
            rt: Ty = t_unknown()
            if len(n.kids) > 0:
                lt = self.expr_ty(n.kids[0])
            if len(n.kids) > 1:
                rt = self.expr_ty(n.kids[1])
            return self.binop_ty(op, lt, rt, self.cur_line)
        if h2.startswith('UnaryOp('):
            op2: str = harg(h2)
            ot: Ty = t_unknown()
            if len(n.kids) > 0:
                ot = self.expr_ty(n.kids[0])
            return self.unary_ty(op2, ot, self.cur_line)
        if h2 == 'Subscript':
            return self.subscript_ty(n)
        if h2 == 'NamedExpr':
            vty0: Ty = t_unknown()
            if len(n.kids) > 1:
                vty0 = self.expr_ty(n.kids[1])
            if len(n.kids) > 0:
                tnames: list[str] = []
                self.target_names(n.kids[0], tnames)
                for wn in tnames:
                    self.bind_scope(wn, vty0)
            return vty0
        if h2 == 'Await':
            if self.cur_async == 0:
                self.fail(self.cur_line, "'await' outside async function")
            if len(n.kids) > 0:
                self.expr_ty(n.kids[0])
            return t_unknown()
        if h2 == 'Starred' or h2 == 'Yield' or h2 == 'YieldFrom':
            for kid in n.kids:
                self.expr_ty(kid)
            return t_unknown()
        if h2.startswith('Attribute('):
            return self.attr_expr_ty(n)
        for kid2 in n.kids:
            self.expr_ty(kid2)
        return t_unknown()
    if k == 'CMP':
        return self.compare_ty(n)
    if k == 'SEQ':
        h3: str = n.head
        if h3 == 'Tuple':
            items: list[Ty] = []
            for kid3 in n.kids:
                items.append(self.expr_ty(kid3))
            return t_tuple(items)
        if h3 == 'List':
            ets: list[Ty] = []
            for kid4 in n.kids:
                ets.append(self.expr_ty(kid4))
            je: Ty = self.join_list(ets)
            if je.k == 'none':
                je = t_unknown()
            return t_list(je)
        if h3 == 'Set':
            ets2: list[Ty] = []
            for kid5 in n.kids:
                ets2.append(self.expr_ty(kid5))
            return t_set(self.join_list(ets2))
        if h3 == 'JoinedStr':
            for kid6 in n.kids:
                self.expr_ty(kid6)
            return Ty('str')
        if h3 == 'ListComp' or h3 == 'GeneratorExp' or h3 == 'SetComp':
            return t_unknown()
        for kid7 in n.kids:
            self.expr_ty(kid7)
        return t_unknown()
    if k == 'LABELED':
        h4: str = n.head
        if h4 == 'IfExp':
            bty: Ty = t_unknown()
            oty: Ty = t_unknown()
            for g in n.groups:
                if g.label == 'test:' and len(g.kids) > 0:
                    self.expr_ty(g.kids[0])
                elif g.label == 'body:' and len(g.kids) > 0:
                    bty = self.expr_ty(g.kids[0])
                elif g.label == 'orelse:' and len(g.kids) > 0:
                    oty = self.expr_ty(g.kids[0])
            return join_ty(bty, oty)
        if h4 == 'Dict':
            kt: Ty = t_unknown()
            vt: Ty = t_unknown()
            hask: int = 0
            hasv: int = 0
            for g2 in n.groups:
                if g2.label == 'key:' and len(g2.kids) > 0:
                    kk: Ty = self.expr_ty(g2.kids[0])
                    if hask == 0:
                        kt = kk
                        hask = 1
                    else:
                        kt = join_ty(kt, kk)
                elif g2.label == 'value:' and len(g2.kids) > 0:
                    vv: Ty = self.expr_ty(g2.kids[0])
                    if hasv == 0:
                        vt = vv
                        hasv = 1
                    else:
                        vt = join_ty(vt, vv)
                elif g2.label == 'unpack:':
                    kt = t_unknown()
                    vt = t_unknown()
            return t_dict(kt, vt)
        if h4 == 'Slice':
            for g3 in n.groups:
                for kid8 in g3.kids:
                    self.expr_ty(kid8)
            return t_unknown()
        if h4.startswith('FormattedValue('):
            for g4 in n.groups:
                for kid9 in g4.kids:
                    self.expr_ty(kid9)
            return Ty('str')
        for g5 in n.groups:
            for kid10 in g5.kids:
                self.expr_ty(kid10)
        return t_unknown()
    if k == 'CALL':
        return self.call_ty(n)
    if k == 'FMT':
        for g6 in n.groups:
            for kid11 in g6.kids:
                self.expr_ty(kid11)
        return Ty('str')
    if k == 'LAMBDA':
        return t_unknown()
    if k == 'LC' or k == 'SCGE' or k == 'DCMP' or k == 'COMPREH':
        return t_unknown()
    return t_unknown()


def _Checker_union_maybe_none(self: Checker, t: Ty, line: int) -> None:
    if self.lenient_none > 0 or self.lenient_attr > 0:
        return
    has_none: int = 0
    has_other: int = 0
    for m in t.elems:
        if m.k == 'none':
            has_none = 1
        elif m.k != 'unknown':
            has_other = 1
    if has_none == 1 and has_other == 1:
        self.fail(line, "this value may be None here; check it first")


def _Checker_base_ty_quiet(self: Checker, n: Node) -> Ty:
    if n.kind == 'LEAF' and n.head.startswith('Name('):
        v: Var = self.find_var(harg(n.head))
        if v.name != '' and (v.ty.k == 'cmod' or v.ty.k == 'cfunc' or v.ty.k == 'classobj' or v.ty.k == 'structreg'):
            return v.ty
    return self.expr_ty(n)


def _Checker_attr_expr_ty(self: Checker, n: Node) -> Ty:
    an: str = harg(n.head)
    if len(an) > 0 and an[0] == '.':
        an = an[1:]
    bty: Ty = t_unknown()
    if len(n.kids) > 0:
        bty = self.base_ty_quiet(n.kids[0])
    return self.attr_ty(bty, an, self.cur_line)


def _Checker_attr_ty(self: Checker, bty: Ty, name: str, line: int) -> Ty:
    if bty.k == 'unknown' or bty.k == 'cfunc' or bty.k == 'exc':
        return t_unknown()
    if bty.k == 'module' or bty.k == 'structtime' or bty.k == 'deque':
        return t_unknown()
    if bty.k == 'union':
        self.union_maybe_none(bty, line)
        return t_unknown()
    if bty.k == 'cmod':
        return t_unknown()
    if bty.k == 'list' or bty.k == 'dict' or bty.k == 'set' or bty.k == 'tuple' or bty.k == 'str' or bty.k == 'bytes':
        return t_unknown()
    if bty.k == 'struct':
        si: StructInfo = self.find_struct(bty.clsname)
        if si.name == '':
            return t_unknown()
        fi: FieldInfo = FieldInfo()
        for f in si.fields:
            if f.name == name:
                fi = f
                break
        if fi.name != '':
            return fi.ty
        return t_unknown()
    if bty.k == 'classobj':
        ci: ClassInfo = self.find_class(bty.clsname)
        if ci.name == '':
            return t_unknown()
        if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
            return t_unknown()
        m: MethodInfo = self.class_method(ci, name)
        if m.name != '':
            if m.kind == 'inst' and ci.uncertain == 0:
                self.fail(line, "'" + ci.name + "." + name + "' is an instance method; take the value on an instance")
            return t_unknown()
        if self.class_has_attr(ci, name):
            return t_unknown()
        return t_unknown()
    if bty.k == 'class':
        ci2: ClassInfo = self.find_class(bty.clsname)
        if ci2.name == '':
            return t_unknown()
        if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
            return t_unknown()
        if ci2.is_enum == 1 and (name == 'name' or name == 'value'):
            return t_unknown()
        m2: MethodInfo = self.class_method(ci2, name)
        if m2.name != '':
            return t_unknown()
        f2: FieldInfo = self.class_field(ci2, name)
        if f2.name != '':
            return f2.ty
        if self.class_has_attr(ci2, name):
            return t_unknown()
        if ci2.uncertain == 1 or ci2.unknown_base == 1 or ci2.has_getattr == 1 or self.lenient_attr > 0:
            return t_unknown()
        self.fail(line, "'" + ci2.name + "' object has no attribute '" + name + "'")
        return t_unknown()
    return t_unknown()


def _Checker_strip_self_sig(self: Checker, sig: FuncSig) -> FuncSig:
    out: FuncSig = FuncSig()
    out.name = sig.name
    out.line = sig.line
    i: int = 0
    while i < len(sig.pos_names):
        out.pos_names.append(sig.pos_names[i])
        out.pos_tys.append(sig.pos_tys[i])
        out.pos_defs.append(sig.pos_defs[i])
        out.pos_deff.append(sig.pos_deff[i])
        i += 1
    out.kw_names = sig.kw_names
    out.kw_tys = sig.kw_tys
    out.kw_defs = sig.kw_defs
    out.kw_deff = sig.kw_deff
    out.has_vararg = sig.has_vararg
    out.vararg_ty = sig.vararg_ty
    out.has_kwarg = sig.has_kwarg
    out.kwarg_ty = sig.kwarg_ty
    out.has_ret = sig.has_ret
    out.ret = sig.ret
    out.posonly = sig.posonly
    if len(out.pos_names) > 0:
        out.pos_names = out.pos_names[1:]
        out.pos_tys = out.pos_tys[1:]
        out.pos_defs = out.pos_defs[1:]
        out.pos_deff = out.pos_deff[1:]
        if out.posonly > 0:
            out.posonly -= 1
    return out


def _Checker_class_ctor_ty(self: Checker, cname: str, arg_tys: list[Ty], kw_names: list[str], kw_tys: list[Ty], line: int, kw_star: int = 0) -> Ty:
    ci: ClassInfo = self.find_class(cname)
    npos: int = len(arg_tys)
    if ci.name == '':
        if self.find_struct(cname).name != '':
            return self.struct_ctor_ty(cname, arg_tys, line)
        return t_inst(cname)
    if ci.is_enum == 1:
        if npos == 1:
            a0: Ty = arg_tys[0]
            if a0.k != 'unknown' and a0.k != 'int' and a0.k != 'bool' and a0.k != 'union':
                self.fail(line, "enum '" + cname + "' expects an int value, got '" + ty_name(a0) + "'")
        return t_inst(cname)
    if ci.is_dc == 1:
        return t_inst(cname)
    if ci.unknown_base == 1 or ci.uncertain == 1:
        return t_inst(cname)
    if ci.has_init == 1:
        self.check_call_sig(self.strip_self_sig(ci.init_sig), cname, arg_tys, [], kw_names, kw_tys, line, kw_star)
        return t_inst(cname)
    if npos > 0 or len(kw_names) > 0:
        self.fail(line, "'" + cname + "' takes no arguments (no __init__)")
    return t_inst(cname)


def _Checker_struct_ctor_ty(self: Checker, sname: str, arg_tys: list[Ty], line: int) -> Ty:
    si: StructInfo = self.find_struct(sname)
    want: int = len(si.fields)
    got: int = len(arg_tys)
    if want != got:
        self.fail(line, "'" + sname + "' takes " + str(want) + " positional arguments but " + str(got) + " were given")
    i: int = 0
    while i < got:
        ft: Ty = si.fields[i].ty
        if tc_assignable(self.classes, ft, arg_tys[i]) == 0:
            self.fail(line, "argument " + str(i + 1) + " of '" + sname + "' expects '" + ty_name(ft) + "', got '" + ty_name(arg_tys[i]) + "'")
        i += 1
    return t_struct(sname)


def _Checker_save_narrow(self: Checker, v: Var) -> None:
    ns: NarrowSave = NarrowSave()
    ns.var = v
    ns.old = v.ty
    self.narrow_stack.append(ns)


def _Checker_restore_narrow(self: Checker, mark: int) -> None:
    while len(self.narrow_stack) > mark:
        ns: NarrowSave = self.narrow_stack.pop()
        ns.var.ty = ns.old


def _Checker_narrow_apply(self: Checker, name: str, pos: int) -> None:
    v: Var = self.find_var(name)
    if v.name == '':
        return
    if v.ty.k != 'union':
        return
    others: list[Ty] = []
    for m in v.ty.elems:
        if m.k != 'none':
            others.append(m)
    if len(others) == len(v.ty.elems):
        return
    self.save_narrow(v)
    if pos == 0:
        v.ty = Ty('none')
    elif len(others) == 1:
        v.ty = others[0]
    else:
        v.ty = t_union(others)


def _Checker_narrow_cond(self: Checker, cond: Node, truth: int) -> None:
    if cond.kind == '':
        return
    if cond.kind == 'BIN' and cond.head.startswith('UnaryOp('):
        if harg(cond.head) == 'not' and len(cond.kids) > 0:
            self.narrow_cond(cond.kids[0], 1 - truth)
        return
    if cond.kind == 'BIN' and cond.head.startswith('BoolOp('):
        op: str = harg(cond.head)
        if op == 'and' and truth == 1:
            for ck in cond.kids:
                self.narrow_cond(ck, 1)
        elif op == 'or' and truth == 0:
            for ck2 in cond.kids:
                self.narrow_cond(ck2, 0)
        return
    if cond.kind == 'CMP' and len(cond.kids) >= 2:
        op2: str = ''
        if len(cond.labels) > 0:
            op2 = cond.labels[0]
        left: Node = cond.kids[0]
        right: Node = cond.kids[1]
        if op2 != 'is' and op2 != 'is not':
            return
        left_none: int = 0
        right_none: int = 0
        if left.kind == 'LEAF' and left.head == 'Constant(None)':
            left_none = 1
        if right.kind == 'LEAF' and right.head == 'Constant(None)':
            right_none = 1
        if left_none + right_none != 1:
            return
        other: Node = left
        if left_none == 1:
            other = right
        nonnone: int = truth
        if op2 == 'is':
            nonnone = 1 - truth
        nm: str = ''
        if other.kind == 'LEAF' and other.head.startswith('Name('):
            nm = harg(other.head)
        elif other.kind == 'BIN' and other.head == 'NamedExpr' and len(other.kids) > 0:
            tnames: list[str] = []
            self.target_names(other.kids[0], tnames)
            if len(tnames) > 0:
                nm = tnames[0]
        if nm != '':
            self.narrow_apply(nm, nonnone)
        return
    # Falsy values can include zero and empty strings as well as None.
    if truth == 0:
        return
    if cond.kind == 'LEAF' and cond.head.startswith('Name('):
        self.narrow_apply(harg(cond.head), truth)
        return
    if cond.kind == 'BIN' and cond.head == 'NamedExpr' and len(cond.kids) > 0:
        tnames2: list[str] = []
        self.target_names(cond.kids[0], tnames2)
        if len(tnames2) > 0:
            self.narrow_apply(tnames2[0], truth)


def _Checker_exec_if(self: Checker, st: Node, conds: list[Node], bodies: list[list[Node]], orelse: list[Node]) -> None:
    i: int = 0
    while i < len(conds):
        mark: int = len(self.narrow_stack)
        j: int = 0
        while j < i:
            self.narrow_cond(conds[j], 0)
            j += 1
        self.narrow_cond(conds[i], 1)
        self.cur_line = st.line
        self.check_block(bodies[i])
        self.restore_narrow(mark)
        i += 1
    if len(orelse) > 0:
        mark2: int = len(self.narrow_stack)
        j2: int = 0
        while j2 < len(conds):
            self.narrow_cond(conds[j2], 0)
            j2 += 1
        self.check_block(orelse)
        self.restore_narrow(mark2)
    if len(orelse) == 0 and len(bodies) == len(conds) and len(bodies) > 0:
        allterm: int = 1
        for b in bodies:
            if (tc_flow_block(self, b) & 1) != 0:
                allterm = 0
        if allterm == 1:
            j3: int = 0
            while j3 < len(conds):
                self.narrow_cond(conds[j3], 0)
                j3 += 1


def _Checker_name_ty(self: Checker, name: str, line: int) -> Ty:
    v: Var = self.find_var(name)
    if v.name != '':
        if v.deleted == 1:
            self.fail(line, "name " + q(name) + " is not defined (deleted above)")
        if v.ty.k == 'cmod':
            self.fail(line, "cimport module cannot be used as a value")
        return v.ty
    f: FuncSig = self.find_func(name)
    if f.name != '':
        return t_unknown()
    if str_list_has(self.builtins, name):
        return t_unknown()
    if str_list_has(self.specials, name):
        return t_unknown()
    if self.lenient_undef > 0 or self.star_import == 1:
        return t_unknown()
    self.fail(line, "undefined name " + q(name))
    return t_unknown()


def _Checker_join_list(self: Checker, ts: list[Ty]) -> Ty:
    if len(ts) == 0:
        return t_unknown()
    acc: Ty = ts[0]
    i: int = 1
    while i < len(ts):
        acc = join_ty(acc, ts[i])
        i += 1
    return acc


def _Checker_unary_ty(self: Checker, op: str, t: Ty, line: int) -> Ty:
    if op == 'not':
        return Ty('bool')
    if is_duck(t.k):
        return t_unknown()
    if t.k == 'unknown' or t.k == 'union' or is_ext_kind(t.k):
        return t_unknown()
    if op == '-' or op == '+':
        if t.k == 'int':
            if t.is_lit == 1 and t.lit_ok == 1:
                lit2: Ty = Ty('int')
                lit2.is_lit = 1
                lit2.lit_ok = 1
                if op == '-':
                    lit2.lit = -t.lit
                else:
                    lit2.lit = t.lit
                return lit2
            if op == '-' and t.is_lit == 1 and t.lit_s == '9223372036854775808':
                # -2^63 is the valid i64 minimum; fold the unary minus.
                lit3: Ty = Ty('int')
                lit3.is_lit = 1
                lit3.lit_ok = 1
                lit3.lit = 0 - 9223372036854775807 - 1
                return lit3
            return t
        if t.k == 'float':
            return t
        if t.k == 'bool':
            return Ty('int')
        self.fail(line, "bad operand type for unary " + op + ": " + q(ty_name(t)))
        return t_unknown()
    if op == '~':
        if is_int_kind(t.k):
            return Ty('int')
        self.fail(line, "bad operand type for unary ~: " + q(ty_name(t)))
        return t_unknown()
    return t_unknown()


def _Checker_binop_ty(self: Checker, op: str, l: Ty, r: Ty, line: int) -> Ty:
    if op == '<<' or op == '>>':
        if l.k == 'big' and (r.k == 'unknown' or r.k == 'union'):
            self.fail(line, "big shift requires a statically typed integer count; use cast_big(count)")
        if r.k == 'big' and l.k != 'big':
            self.fail(line, "a big shift count requires a big left operand")
    if l.k == 'union':
        self.union_maybe_none(l, line)
    if r.k == 'union':
        self.union_maybe_none(r, line)
    if is_duck(l.k) or is_duck(r.k):
        return t_unknown()
    if l.k == 'unknown' or r.k == 'unknown' or l.k == 'union' or r.k == 'union':
        return t_unknown()
    if is_ext_kind(l.k) or is_ext_kind(r.k):
        return t_unknown()
    if op == '%' and l.k == 'str':
        return Ty('str')
    if op == '%' and l.k == 'bytes':
        return Ty('bytes')
    if op == '|' and l.k == 'dict' and r.k == 'dict':
        return t_dict(join_ty(l.elems[0], r.elems[0]), join_ty(l.elems[1], r.elems[1]))
    if op == '%' and l.k == 'str':
        return Ty('str')
    if l.k == 'set' and r.k == 'set' and (op == '|' or op == '&' or op == '^' or op == '-'):
        return l
    if op == '+':
        if l.k == 'str' and r.k == 'str':
            return Ty('str')
        if l.k == 'bytes' and r.k == 'bytes':
            return Ty('bytes')
        if l.k == 'list' and r.k == 'list':
            return t_list(join_ty(l.elems[0], r.elems[0]))
        if l.k == 'tuple' and r.k == 'tuple':
            items: list[Ty] = []
            for e in l.elems:
                items.append(e)
            for e2 in r.elems:
                items.append(e2)
            return t_tuple(items)
        if l.k == 'list' and r.k == 'tuple':
            acc0: Ty = l.elems[0]
            for e3 in r.elems:
                acc0 = join_ty(acc0, e3)
            return t_list(acc0)
        if l.k == 'tuple' and r.k == 'list':
            items3: list[Ty] = []
            for e4 in l.elems:
                items3.append(e4)
            items3.append(r.elems[0])
            return t_tuple(items3)
        if is_num_kind(l.k) and is_num_kind(r.k):
            if l.k == 'float' or r.k == 'float':
                return Ty('float')
            return Ty('int')
        self.fail(line, "unsupported operand type(s) for +: " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '-':
        if is_num_kind(l.k) and is_num_kind(r.k):
            if l.k == 'float' or r.k == 'float':
                return Ty('float')
            return Ty('int')
        self.fail(line, "unsupported operand type(s) for -: " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '*':
        if is_num_kind(l.k) and is_num_kind(r.k):
            if l.k == 'float' or r.k == 'float':
                return Ty('float')
            return Ty('int')
        if l.k == 'str' and is_int_kind(r.k):
            return Ty('str')
        if is_int_kind(l.k) and r.k == 'str':
            return Ty('str')
        if l.k == 'list' and is_int_kind(r.k):
            return l
        if is_int_kind(l.k) and r.k == 'list':
            return r
        if l.k == 'tuple' and is_int_kind(r.k):
            return l
        if is_int_kind(l.k) and r.k == 'tuple':
            return r
        if l.k == 'bytes' and is_int_kind(r.k):
            return Ty('bytes')
        self.fail(line, "unsupported operand type(s) for *: " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '/':
        if is_num_kind(l.k) and is_num_kind(r.k):
            return Ty('float')
        self.fail(line, "unsupported operand type(s) for /: " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '//' or op == '%':
        if is_num_kind(l.k) and is_num_kind(r.k):
            if l.k == 'float' or r.k == 'float':
                return Ty('float')
            return Ty('int')
        self.fail(line, "unsupported operand type(s) for " + op + ": " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '**':
        if is_num_kind(l.k) and is_num_kind(r.k):
            if l.k == 'float' or r.k == 'float':
                return Ty('float')
            return Ty('int')
        self.fail(line, "unsupported operand type(s) for **: " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    if op == '<<' or op == '>>' or op == '&' or op == '|' or op == '^':
        if is_int_kind(l.k) and is_int_kind(r.k):
            return Ty('int')
        self.fail(line, "unsupported operand type(s) for " + op + ": " + q(ty_name(l)) + " and " + q(ty_name(r)))
        return t_unknown()
    return t_unknown()


def _Checker_orderable(self: Checker, a: Ty, b: Ty) -> bool:
    if a.k == 'unknown' or b.k == 'unknown':
        return True
    if a.k == 'union' and len(a.elems) == 2:
        if (a.elems[0].k == 'none' and a.elems[1].k in ('str', 'bytes')) or (a.elems[1].k == 'none' and a.elems[0].k in ('str', 'bytes')):
            return False
    if b.k == 'union' and len(b.elems) == 2:
        if (b.elems[0].k == 'none' and b.elems[1].k in ('str', 'bytes')) or (b.elems[1].k == 'none' and b.elems[0].k in ('str', 'bytes')):
            return False
    if a.k == 'union' or b.k == 'union':
        return True
    if is_duck(a.k) or is_duck(b.k):
        return True
    if is_num_kind(a.k) and is_num_kind(b.k):
        return True
    if is_ext_kind(a.k) or is_ext_kind(b.k):
        return True
    if a.k == 'set' and b.k == 'set':
        return True
    if a.k == b.k:
        if a.k == 'str' or a.k == 'bytes':
            return True
    return False


def _Checker_compare_ty(self: Checker, n: Node) -> Ty:
    first: Ty = t_unknown()
    if len(n.kids) > 0:
        first = self.expr_ty(n.kids[0])
    i: int = 1
    while i < len(n.kids):
        right: Ty = self.expr_ty(n.kids[i])
        op: str = ''
        if i - 1 < len(n.labels):
            op = n.labels[i - 1]
        if op == '<' or op == '<=' or op == '>' or op == '>=':
            if not self.orderable(first, right):
                self.fail(self.cur_line, q(ty_name(first)) + " and " + q(ty_name(right)) + " are not orderable")
        first = right
        i += 1
    return Ty('bool')


def _Checker_subscript_ty(self: Checker, n: Node) -> Ty:
    bty: Ty = t_unknown()
    if len(n.kids) > 0:
        bty = self.expr_ty(n.kids[0])
    if bty.k == 'union':
        self.union_maybe_none(bty, self.cur_line)
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if is_duck(bty.k):
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if bty.k == 'cptr':
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        if len(bty.elems) > 0:
            return bty.elems[0]
        return t_unknown()
    if bty.k == 'buffer':
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if bty.k == 'structtime':
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if bty.k == 'deque':
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if bty.k == 'unknown' or bty.k == 'union':
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if is_ext_kind(bty.k):
        if len(n.kids) > 1:
            self.expr_ty(n.kids[1])
        return t_unknown()
    if len(n.kids) > 1:
        if self.is_slice_node(n.kids[1]):
            self.expr_ty(n.kids[1])
            if bty.k == 'str':
                return Ty('str')
            if bty.k == 'bytes':
                return Ty('bytes')
            if bty.k == 'range':
                return Ty('range')
            return bty
        ity: Ty = self.expr_ty(n.kids[1])
        if bty.k == 'dict':
            if ity.k != 'unknown' and ity.k != 'union':
                if tc_assignable(self.classes, bty.elems[0], ity) == 0:
                    self.fail(self.cur_line, "dict key type is " + q(ty_name(bty.elems[0])) + ", got " + q(ty_name(ity)))
            return bty.elems[1]
        if bty.k == 'list':
            return bty.elems[0]
        if bty.k == 'tuple':
            if n.kids[1].kind == 'LEAF' and n.kids[1].head.startswith('Constant('):
                inner: str = harg(n.kids[1].head)
                idx: int = 0
                ok: int = 1
                for cc in inner:
                    if cc < '0' or cc > '9':
                        ok = 0
                        break
                    idx = idx * 10 + ord(cc) - 48
                if ok == 1 and idx < len(bty.elems):
                    return bty.elems[idx]
            return t_unknown()
        if bty.k == 'str':
            return Ty('str')
        if bty.k == 'bytes':
            return Ty('int')
        if bty.k == 'range':
            return Ty('int')
        self.fail(self.cur_line, q(ty_name(bty)) + " object is not subscriptable")
        return t_unknown()
    return t_unknown()


def _Checker_is_slice_node(self: Checker, n: Node) -> bool:
    if n.kind == 'LABELED' and n.head == 'Slice':
        return True
    if n.kind == 'CALL':
        for g in n.groups:
            if g.label == 'func:' and len(g.kids) > 0:
                fn: Node = g.kids[0]
                if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                    if harg(fn.head) == 'slice':
                        return True
    return False


def _Checker_iter_elem(self: Checker, t: Ty, line: int) -> Ty:
    if t.k == 'list' or t.k == 'set':
        return t.elems[0]
    if t.k == 'str':
        return Ty('str')
    if t.k == 'bytes':
        return Ty('int')
    if t.k == 'dict':
        return t.elems[0]
    if t.k == 'range':
        return Ty('int')
    if t.k == 'tuple':
        return t_unknown()
    if t.k == 'gen':
        if len(t.elems) > 0:
            return t.elems[0]
        return t_unknown()
    if is_duck(t.k):
        return t_unknown()
    if t.k == 'deque' or t.k == 'structtime':
        return t_unknown()
    if t.k == 'unknown' or t.k == 'union' or t.k == 'class':
        return t_unknown()
    if is_ext_kind(t.k):
        return t_unknown()
    if t.k == 'range':
        return Ty('int')
    if t.k == 'file':
        return Ty('str')
    self.fail(line, q(ty_name(t)) + " object is not iterable")
    return t_unknown()


def _Checker_call_ty(self: Checker, n: Node) -> Ty:
    fnode: Node = Node()
    arg_nodes: list[Node] = []
    kw_names: list[str] = []
    kw_nodes: list[Node] = []
    kw_star: int = 0
    for g in n.groups:
        if g.label == 'func:' and len(g.kids) > 0:
            fnode = g.kids[0]
        elif g.label == 'args:':
            for kid in g.kids:
                arg_nodes.append(kid)
        elif g.label.startswith('keyword '):
            knm0: str = g.label[8:len(g.label) - 1]
            if knm0 == '**':
                # **dict may supply any required or optional keyword.
                kw_star = 1
            else:
                kw_names.append(knm0)
                if len(g.kids) > 0:
                    kw_nodes.append(g.kids[0])
    arg_tys: list[Ty] = []
    star_unknown: int = 0
    for an in arg_nodes:
        if an.kind == 'BIN' and an.head == 'Starred':
            in0: Node = Node()
            if len(an.kids) > 0:
                in0 = an.kids[0]
                ity: Ty = self.expr_ty(in0)
                if in0.kind == 'SEQ' and (in0.head == 'Tuple' or in0.head == 'List'):
                    j0: int = 0
                    while j0 < len(in0.kids):
                        arg_tys.append(t_unknown())
                        j0 += 1
                elif ity.k == 'tuple' and len(ity.elems) > 0:
                    j1: int = 0
                    while j1 < len(ity.elems):
                        arg_tys.append(t_unknown())
                        j1 += 1
                else:
                    star_unknown = 1
            else:
                star_unknown = 1
        else:
            arg_tys.append(self.expr_ty(an))
    kw_tys: list[Ty] = []
    for kn in kw_nodes:
        kw_tys.append(self.expr_ty(kn))
    if fnode.kind == 'LEAF' and fnode.head.startswith('Name('):
        fname: str = harg(fnode.head)
        sig: FuncSig = self.find_func(fname)
        if sig.name != '':
            if star_unknown == 0:
                self.check_call_sig(sig, fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line, kw_star)
            return sig.ret
        if fname == 'setattr' or fname == 'delattr':
            if len(arg_nodes) > 0:
                n0: Node = arg_nodes[0]
                if n0.kind == 'LEAF' and n0.head.startswith('Name('):
                    vv0: Var = self.find_var(harg(n0.head))
                    if vv0.name != '' and vv0.ty.k == 'class':
                        cd0: ClassInfo = self.find_class(vv0.ty.clsname)
                        if cd0.name != '':
                            cd0.has_getattr = 1
        if str_list_has(self.builtins, fname):
            return self.builtin_ty(fname, arg_tys, arg_nodes, kw_names, kw_tys, self.cur_line)
        if self.find_class(fname).name != '' or self.find_struct(fname).name != '':
            return self.class_ctor_ty(fname, arg_tys, kw_names, kw_tys, self.cur_line, kw_star)
        v: Var = self.find_var(fname)
        if v.name != '':
            if v.deleted == 1:
                self.fail(self.cur_line, "name " + q(fname) + " is not defined (deleted above)")
            if v.ty.k == 'int' or v.ty.k == 'float' or v.ty.k == 'str' or v.ty.k == 'bool':
                self.fail(self.cur_line, q(ty_name(v.ty)) + " object is not callable")
            if v.ty.k == 'none':
                self.fail(self.cur_line, "None object is not callable")
            if v.ty.k == 'list' or v.ty.k == 'dict' or v.ty.k == 'tuple' or v.ty.k == 'set':
                self.fail(self.cur_line, q(ty_name(v.ty)) + " object is not callable")
            if v.ty.k == 'classobj':
                return self.class_ctor_ty(v.ty.clsname, arg_tys, kw_names, kw_tys, self.cur_line, kw_star)
            if v.ty.k == 'cfunc':
                if len(kw_names) > 0:
                    self.fail(self.cur_line, "C function does not take keyword arguments")
                return t_unknown()
            return t_unknown()
        self.name_ty(fname, self.cur_line)
        return t_unknown()
    if fnode.kind == 'BIN' and fnode.head.startswith('Attribute('):
        mname: str = harg(fnode.head)
        if len(mname) > 0 and mname[0] == '.':
            mname = mname[1:]
        bty: Ty = t_unknown()
        if len(fnode.kids) > 0:
            bty = self.base_ty_quiet(fnode.kids[0])
        if bty.k == 'cmod':
            for an2 in arg_nodes:
                if an2.kind == 'LAMBDA':
                    self.fail(self.cur_line, "lambda cannot be used as a C callback")
        return self.method_ty(bty, mname, arg_tys, kw_names, kw_tys, kw_star, self.cur_line)
    self.expr_ty(fnode)
    return t_unknown()


def _Checker_check_call_sig(self: Checker, sig: FuncSig, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int, kw_star: int = 0) -> None:
    npos: int = len(arg_tys)
    np: int = len(sig.pos_names)
    ndef: int = 0
    for d in sig.pos_defs:
        if d == 1:
            ndef += 1
    maxpos: int = np
    minpos: int = np - ndef
    if npos > maxpos and sig.has_vararg == 0:
        nargss: str = " positional arguments"
        were: str = " were given"
        if maxpos == 1:
            nargss = " positional argument"
        if npos == 1:
            were = " was given"
        self.fail(line, "function " + q(fname) + " takes " + str(maxpos) + nargss + " but " + str(npos) + were)
    i: int = 0
    while i < npos and i < np:
        want: Ty = sig.pos_tys[i]
        got: Ty = arg_tys[i]
        if want.k != 'unknown' and got.k != 'unknown' and tc_assignable(self.classes, want, got) == 0:
            self.fail(line, "argument " + q(sig.pos_names[i]) + " of " + q(fname) + " expects " + q(ty_name(want)) + ", got " + q(ty_name(got)))
        i += 1
    provided: list[str] = []
    j: int = 0
    while j < len(kw_names):
        kn: str = kw_names[j]
        kty: Ty = kw_tys[j]
        po: int = 0
        pi: int = 0
        while pi < np:
            if sig.pos_names[pi] == kn:
                if pi < sig.posonly:
                    po = 1
                break
            pi += 1
        if po == 1 and sig.has_kwarg == 1:
            # A keyword matching a positional-only parameter is captured by **kw,
            # separate from any positionally bound slot of the same name.
            if pi >= npos and sig.pos_defs[pi] == 0:
                self.fail(line, "function " + q(fname) + " missing required argument: " + q(sig.pos_names[pi]))
            if sig.kwarg_ty.k != 'unknown' and kty.k != 'unknown' and tc_assignable(self.classes, sig.kwarg_ty, kty) == 0:
                self.fail(line, "argument " + q(kn) + " of " + q(fname) + " expects " + q(ty_name(sig.kwarg_ty)) + ", got " + q(ty_name(kty)))
            provided.append(kn)
            j += 1
            continue
        if po == 1:
            if sig.pos_defs[pi] == 0:
                self.fail(line, q(kn) + " is a positional-only argument of " + q(fname))
        if pi < np:
            if pi < npos:
                self.fail(line, q(fname) + " got multiple values for argument " + q(kn))
            if sig.pos_tys[pi].k != 'unknown' and kty.k != 'unknown' and tc_assignable(self.classes, sig.pos_tys[pi], kty) == 0:
                self.fail(line, "argument " + q(kn) + " of " + q(fname) + " expects " + q(ty_name(sig.pos_tys[pi])) + ", got " + q(ty_name(kty)))
            provided.append(kn)
        else:
            ki: int = 0
            found: int = 0
            while ki < len(sig.kw_names):
                if sig.kw_names[ki] == kn:
                    found = 1
                    if sig.kw_tys[ki].k != 'unknown' and kty.k != 'unknown' and tc_assignable(self.classes, sig.kw_tys[ki], kty) == 0:
                        self.fail(line, "argument " + q(kn) + " of " + q(fname) + " expects " + q(ty_name(sig.kw_tys[ki])) + ", got " + q(ty_name(kty)))
                    break
                ki += 1
            if found == 0:
                if sig.has_kwarg == 1:
                    provided.append(kn)
                else:
                    self.fail(line, q(fname) + " got an unexpected keyword argument " + q(kn))
        j += 1
    if kw_star == 0:
        mi: int = npos
        while mi < minpos:
            if not str_list_has(kw_names, sig.pos_names[mi]):
                self.fail(line, "function " + q(fname) + " missing required argument: " + q(sig.pos_names[mi]))
            mi += 1
        ki2: int = 0
        while ki2 < len(sig.kw_names):
            if sig.kw_defs[ki2] == 0 and not str_list_has(provided, sig.kw_names[ki2]) and not str_list_has(kw_names, sig.kw_names[ki2]):
                self.fail(line, "function " + q(fname) + " missing required argument: " + q(sig.kw_names[ki2]))
            ki2 += 1
