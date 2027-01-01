# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
def _Checker_method_ty(self: Checker, bty: Ty, name: str, arg_tys: list[Ty], kw_names: list[str], kw_tys: list[Ty], kw_star: int, line: int) -> Ty:
    nkw: int = len(kw_names)
    if bty.k == 'unknown' or bty.k == 'union' or is_ext_kind(bty.k):
        return t_unknown()
    if bty.k == 'module':
        return self.check_module_call(bty.clsname, name, arg_tys, line)
    if bty.k == 'structtime' or bty.k == 'deque':
        return t_unknown()
    if bty.k == 'gen':
        if name == 'send' and len(arg_tys) > 0 and len(bty.elems) > 1:
            want: Ty = bty.elems[1]
            if want.k != 'unknown' and arg_tys[0].k != 'unknown' and tc_assignable(self.classes, want, arg_tys[0]) == 0:
                self.fail(line, "send() expects " + q(ty_name(want)) + ", got " + q(ty_name(arg_tys[0])))
        return t_unknown()
    if bty.k == 'cmod':
        return self.check_cmod_call(bty.clsname, name, arg_tys, nkw, line)
    if bty.k == 'cfunc':
        if nkw > 0:
            self.fail(line, "C function does not take keyword arguments")
        return t_unknown()
    if bty.k == 'classobj':
        ci: ClassInfo = self.find_class(bty.clsname)
        if ci.name == '':
            return t_unknown()
        m: MethodInfo = self.class_method(ci, name)
        if m.name == '':
            return t_unknown()
        if m.kind == 'dyn':
            return t_unknown()
        self.check_method_default_use(m, m.sig, arg_tys, nkw, line, kw_star)
        if m.kind == 'inst':
            self.check_call_sig(m.sig, name, arg_tys, [], kw_names, kw_tys, line, kw_star)
        elif m.kind == 'class':
            self.check_call_sig(self.strip_self_sig(m.sig), name, arg_tys, [], kw_names, kw_tys, line, kw_star)
        elif m.kind == 'static':
            self.check_call_sig(m.sig, name, arg_tys, [], kw_names, kw_tys, line, kw_star)
        return m.sig.ret
    if bty.k == 'class':
        ci2: ClassInfo = self.find_class(bty.clsname)
        if ci2.name == '':
            return t_unknown()
        m2: MethodInfo = self.class_method(ci2, name)
        if m2.name == '':
            if self.class_has_attr(ci2, name):
                return t_unknown()
            if len(name) > 4 and name[0] == '_' and name[1] == '_' and name[len(name) - 1] == '_' and name[len(name) - 2] == '_':
                return t_unknown()
            if ci2.uncertain == 1 or ci2.unknown_base == 1 or ci2.has_getattr == 1 or self.lenient_attr > 0:
                return t_unknown()
            self.fail(line, "'" + ci2.name + "' object has no method '" + name + "'")
            return t_unknown()
        if m2.kind == 'dyn':
            return t_unknown()
        msig: FuncSig = m2.sig
        self.check_method_default_use(m2, msig, arg_tys, nkw, line, kw_star)
        if m2.kind == 'inst' or m2.kind == 'class':
            self.check_call_sig(self.strip_self_sig(msig), m2.name, arg_tys, [], kw_names, kw_tys, line, kw_star)
        elif m2.kind == 'static':
            self.check_call_sig(msig, m2.name, arg_tys, [], kw_names, kw_tys, line, kw_star)
        return msig.ret
    if bty.k == 'struct':
        return t_unknown()
    if name == 'splitlines' and bty.k in ('str', 'bytes'):
        return t_list(t_scalar(bty.k))
    if nkw > 0:
        return t_unknown()
    if bty.k == 'int' or bty.k == 'float' or bty.k == 'bool':
        if name == 'bit_length' or name == 'bit_count':
            return Ty('int')
        if name == 'as_integer_ratio':
            return t_tuple([t_scalar('int'), t_scalar('int')])
        if name == 'is_integer':
            return Ty('bool')
        if name == 'to_bytes':
            return t_scalar('bytes')
        if name == 'hex' or name == 'fromhex' or name == 'from_bytes':
            return t_unknown()
        if name == 'conjugate' or name == 'real' or name == 'imag' or name == 'numerator' or name == 'denominator':
            return bty
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'str':
        if name == 'upper' or name == 'lower' or name == 'strip' or name == 'lstrip' or name == 'rstrip':
            return Ty('str')
        if name == 'title' or name == 'capitalize' or name == 'casefold' or name == 'swapcase':
            return Ty('str')
        if name == 'removeprefix' or name == 'removesuffix':
            return Ty('str')
        if name == 'split' or name == 'rsplit':
            return t_list(t_scalar('str'))
        if name == 'join':
            return Ty('str')
        if name == 'replace':
            return Ty('str')
        if name == 'find' or name == 'rfind' or name == 'count' or name == 'index' or name == 'rindex':
            return Ty('int')
        if name == 'startswith' or name == 'endswith':
            return Ty('bool')
        if name == 'isdigit' or name == 'isalpha' or name == 'isspace' or name == 'isupper' or name == 'islower':
            return Ty('bool')
        if name == 'isnumeric' or name == 'isalnum' or name == 'isdecimal' or name == 'isidentifier':
            return Ty('bool')
        if name == 'isprintable' or name == 'istitle' or name == 'isascii':
            return Ty('bool')
        if name == 'format' or name == 'format_map':
            return Ty('str')
        if name == 'zfill' or name == 'ljust' or name == 'rjust' or name == 'center':
            return Ty('str')
        if name == 'expandtabs' or name == 'translate':
            return Ty('str')
        if name == 'partition' or name == 'rpartition':
            return t_tuple([t_scalar('str'), t_scalar('str'), t_scalar('str')])
        if name == 'encode':
            return Ty('bytes')
        if name == 'decode':
            return Ty('str')
        if name == 'maketrans':
            return t_unknown()
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'list':
        e: Ty = bty.elems[0]
        if name == 'append':
            if len(arg_tys) == 1:
                if e.k == 'none' or e.k == 'unknown':
                    return t_unknown()
                if e.k == 'int' and arg_tys[0].k == 'float' and e.locked == 0:
                    return t_unknown()
                if e.k != 'unknown' and arg_tys[0].k != 'unknown' and tc_assignable(self.classes, e, arg_tys[0]) == 0:
                    self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(arg_tys[0])))
            return t_unknown()
        if name == 'extend':
            if len(arg_tys) == 1:
                ie: Ty = self.iter_elem(arg_tys[0], line)
                if e.k != 'unknown' and ie.k != 'unknown' and tc_assignable(self.classes, e, ie) == 0:
                    self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(ie)))
            return t_unknown()
        if name == 'insert':
            if len(arg_tys) == 2:
                if e.k != 'unknown' and arg_tys[1].k != 'unknown' and tc_assignable(self.classes, e, arg_tys[1]) == 0:
                    self.fail(line, "list element type is " + q(ty_name(e)) + ", got " + q(ty_name(arg_tys[1])))
            return t_unknown()
        if name == 'remove':
            return t_unknown()
        if name == 'pop':
            return e
        if name == 'index' or name == 'count':
            return Ty('int')
        if name == 'sort' or name == 'reverse' or name == 'clear':
            return t_unknown()
        if name == 'copy':
            return bty
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'dict':
        kt: Ty = bty.elems[0]
        vt: Ty = bty.elems[1]
        if name == 'get':
            if len(arg_tys) > 0:
                if kt.k != 'unknown' and arg_tys[0].k != 'unknown' and tc_assignable(self.classes, kt, arg_tys[0]) == 0:
                    self.fail(line, "dict key type is " + q(ty_name(kt)) + ", got " + q(ty_name(arg_tys[0])))
            if vt.k == 'unknown':
                return t_unknown()
            if len(arg_tys) > 1:
                dt0: Ty = arg_tys[1]
                if dt0.k == 'unknown':
                    return t_unknown()
                if join_ty(vt, dt0).k != 'unknown':
                    return join_ty(vt, dt0)
                return t_union([vt, dt0])
            return t_union([vt, Ty('none')])
        if name == 'keys':
            return t_list(kt)
        if name == 'values':
            return t_list(vt)
        if name == 'items':
            return t_list(t_tuple([kt, vt]))
        if name == 'pop':
            if len(arg_tys) > 1 and vt.k != 'unknown' and arg_tys[1].k != 'unknown':
                if join_ty(vt, arg_tys[1]).k != 'unknown':
                    return join_ty(vt, arg_tys[1])
                return t_union([vt, arg_tys[1]])
            return vt
        if name == 'setdefault':
            if vt.k == 'unknown':
                return t_unknown()
            if len(arg_tys) > 1:
                dt1: Ty = arg_tys[1]
                if dt1.k == 'unknown':
                    return t_unknown()
                if join_ty(vt, dt1).k != 'unknown':
                    return join_ty(vt, dt1)
                return t_union([vt, dt1])
            return t_union([vt, Ty('none')])
        if name == 'update' or name == 'clear':
            return t_unknown()
        if name == 'copy':
            return bty
        if name == 'popitem':
            return t_tuple([kt, vt])
        if name == 'most_common':
            return t_list(t_tuple([kt, t_scalar('int')]))
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'tuple':
        if name == 'count' or name == 'index':
            return Ty('int')
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'bytes':
        if name == 'decode':
            return Ty('str')
        if name == 'upper' or name == 'lower' or name == 'strip' or name == 'lstrip' or name == 'rstrip':
            return Ty('bytes')
        if name == 'capitalize' or name == 'title' or name == 'swapcase':
            return Ty('bytes')
        if name == 'startswith' or name == 'endswith':
            return Ty('bool')
        if name == 'find' or name == 'rfind' or name == 'rindex' or name == 'count':
            return Ty('int')
        if name == 'join' or name == 'replace' or name == 'translate':
            return Ty('bytes')
        if name == 'isascii':
            return Ty('bool')
        if name == 'split':
            return t_list(Ty('bytes'))
        if name == 'partition' or name == 'rpartition':
            return t_tuple([Ty('bytes'), Ty('bytes'), Ty('bytes')])
        if name == 'hex':
            return Ty('str')
        self.fail(line, "bytes has no method " + q(name))
        return t_unknown()
    if bty.k == 'set':
        if name == 'add' or name == 'remove' or name == 'discard':
            return t_unknown()
        if name == 'pop':
            return bty.elems[0]
        if name == 'clear' or name == 'update':
            return t_unknown()
        if name == 'copy' or name == 'union' or name == 'intersection' or name == 'difference' or name == 'symmetric_difference':
            return bty
        if name == 'difference_update' or name == 'intersection_update' or name == 'symmetric_difference_update':
            return t_unknown()
        if name == 'issubset' or name == 'issuperset' or name == 'isdisjoint':
            return Ty('bool')
        self.fail(line, q(ty_name(bty)) + " object has no method " + q(name))
        return t_unknown()
    if bty.k == 'file':
        if name == 'read' or name == 'readline':
            return Ty('str')
        if name == 'readlines':
            return t_list(Ty('str'))
        if name == 'write' or name == 'seek' or name == 'tell' or name == 'fileno' or name == 'truncate':
            return Ty('int')
        if name == 'writelines':
            return t_unknown()
        if name == 'isatty' or name == 'readable' or name == 'writable' or name == 'seekable':
            return Ty('bool')
        if name == 'close' or name == 'flush' or name == '__exit__':
            return t_unknown()
        if name == '__enter__':
            return bty
        self.fail(line, "file object has no method " + q(name))
        return t_unknown()
    return t_unknown()


def _Checker_builtin_ty(self: Checker, fname: str, arg_tys: list[Ty], arg_nodes: list[Node], kw_names: list[str], kw_tys: list[Ty], line: int) -> Ty:
    if fname == 'print':
        jj: int = 0
        while jj < len(arg_tys):
            if arg_tys[jj].k == 'struct':
                self.fail(line, "cannot print a struct value; print its fields instead")
            jj += 1
        j: int = 0
        while j < len(kw_names):
            kw: str = kw_names[j]
            if kw == 'sep':
                if kw_tys[j].k != 'unknown' and kw_tys[j].k != 'str':
                    self.fail(line, "print() " + q('sep') + " must be a string, got " + q(ty_name(kw_tys[j])))
            elif kw == 'end' or kw == 'file' or kw == 'flush':
                pass
            else:
                self.fail(line, "print() got an unexpected keyword argument " + q(kw))
            j += 1
        return t_unknown()
    if fname == 'len':
        if len(arg_tys) == 1:
            t: Ty = arg_tys[0]
            if is_duck(t.k):
                return Ty('int')
            if t.k == 'int' or t.k == 'float' or t.k == 'bool':
                self.fail(line, "object of type " + q(ty_name(t)) + " has no len()")
            if t.k == 'none':
                self.fail(line, "object of type " + q('None') + " has no len()")
        return Ty('int')
    if fname == 'range':
        return Ty('range')
    if fname == 'int':
        if len(arg_tys) == 1:
            t2: Ty = arg_tys[0]
            if is_duck(t2.k):
                return Ty('int')
            if not is_num_kind(t2.k) and t2.k != 'str' and t2.k != 'bytes' and t2.k != 'unknown' and t2.k != 'union' and t2.k != 'bool' and not is_ext_kind(t2.k):
                self.fail(line, "int() argument must be a number or a string, not " + q(ty_name(t2)))
        return Ty('int')
    if fname == 'float':
        if len(arg_tys) == 1:
            t3: Ty = arg_tys[0]
            if is_duck(t3.k):
                return Ty('float')
            if not is_num_kind(t3.k) and t3.k != 'str' and t3.k != 'bytes' and t3.k != 'unknown' and t3.k != 'union' and not is_ext_kind(t3.k):
                self.fail(line, "float() argument must be a number or a string, not " + q(ty_name(t3)))
        return Ty('float')
    if fname == 'str':
        return Ty('str')
    if fname == 'bool':
        return Ty('bool')
    if fname == 'open':
        return Ty('file')
    if fname == 'abs':
        if len(arg_tys) == 1:
            if arg_tys[0].k == 'int' or arg_tys[0].k == 'float':
                return arg_tys[0]
        return t_unknown()
    if fname == 'min' or fname == 'max':
        if len(arg_tys) == 1:
            if arg_tys[0].k == 'list' or arg_tys[0].k == 'set':
                return arg_tys[0].elems[0]
            return t_unknown()
        if len(arg_tys) > 1:
            acc: Ty = arg_tys[0]
            i2: int = 1
            while i2 < len(arg_tys):
                acc = join_ty(acc, arg_tys[i2])
                i2 += 1
            return acc
        return t_unknown()
    if fname == 'sorted':
        if len(arg_tys) > 0:
            if arg_tys[0].k == 'list' or arg_tys[0].k == 'tuple' or arg_tys[0].k == 'set':
                return t_list(arg_tys[0].elems[0])
            if arg_tys[0].k == 'str':
                return t_list(Ty('str'))
        return t_unknown()
    if fname == 'sum':
        if len(arg_tys) > 0:
            t0s: Ty = arg_tys[0]
            if t0s.k == 'list' or t0s.k == 'tuple' or t0s.k == 'set':
                ei_s: int = 0
                while ei_s < len(t0s.elems):
                    if t0s.elems[ei_s].k == 'float':
                        return Ty('float')
                    ei_s += 1
        if len(arg_tys) > 1 and arg_tys[1].k == 'float':
            return Ty('float')
        kws: int = 0
        while kws < len(kw_names):
            if kw_names[kws] == 'start' and kw_tys[kws].k == 'float':
                return Ty('float')
            kws += 1
        return Ty('int')
    if fname == 'isinstance' or fname == 'issubclass' or fname == 'hasattr' or fname == 'callable':
        return Ty('bool')
    if fname == 'input':
        return Ty('str')
    if fname == 'ord':
        return Ty('int')
    if fname == 'chr':
        return Ty('str')
    if fname == 'repr' or fname == 'ascii' or fname == 'hex' or fname == 'bin' or fname == 'oct' or fname == 'format':
        return Ty('str')
    if fname == 'divmod':
        if len(arg_tys) > 0 and (arg_tys[0].k == 'float' or (len(arg_tys) > 1 and arg_tys[1].k == 'float')):
            return t_tuple([Ty('float'), Ty('float')])
        return t_tuple([Ty('int'), Ty('int')])
    # Low-level weakref primitives: _weakref_new returns an unknown side-table node
    # (not int); _weakref_count returns the live weakref count (int).
    if fname == '_weakref_count':
        return Ty('int')
    if fname == 'round':
        if len(arg_tys) > 0 and arg_tys[0].k == 'float':
            has_nd: int = 0
            if len(arg_tys) > 1:
                if arg_tys[1].k == 'none':
                    return Ty('int')
                has_nd = 1
            kr: int = 0
            while kr < len(kw_names):
                if kw_names[kr] == 'ndigits':
                    if kw_tys[kr].k == 'none':
                        return Ty('int')
                    has_nd = 1
                kr += 1
            if has_nd == 1:
                return Ty('float')
            return Ty('int')
        return Ty('int')
    if fname == 'pow':
        if len(arg_tys) > 0 and arg_tys[0].k == 'float':
            return Ty('float')
        if len(arg_tys) > 1 and arg_tys[1].k == 'float':
            return Ty('float')
        kp: int = 0
        while kp < len(kw_names):
            if (kw_names[kp] == 'base' or kw_names[kp] == 'exp') and kw_tys[kp].k == 'float':
                return Ty('float')
            kp += 1
        return Ty('int')
    if fname == 'list':
        if len(arg_tys) == 1:
            if arg_tys[0].k == 'list' or arg_tys[0].k == 'set':
                return t_list(arg_tys[0].elems[0])
            if arg_tys[0].k == 'str':
                return t_list(Ty('str'))
            if arg_tys[0].k == 'range':
                return t_list(t_scalar('int'))
            if arg_tys[0].k == 'dict':
                return t_list(arg_tys[0].elems[0])
        return t_list(t_unknown())
    if fname == 'dict':
        return t_dict(t_unknown(), t_unknown())
    if fname == 'set' or fname == 'frozenset':
        if len(arg_tys) == 1:
            if arg_tys[0].k == 'list' or arg_tys[0].k == 'set' or arg_tys[0].k == 'tuple':
                return t_set(arg_tys[0].elems[0])
        return t_set(t_unknown())
    if fname == 'tuple':
        return t_tuple([])
    if fname == 'cast_big':
        return Ty('big')
    if fname == 'cast_int':
        return Ty('int')
    if fname == 'cast_i8':
        return Ty('i8')
    if fname == 'cast_i16':
        return Ty('i16')
    if fname == 'cast_i32':
        return Ty('i32')
    if fname == 'cast_i64':
        return Ty('i64')
    if fname == 'cast_u8':
        return Ty('u8')
    if fname == 'cast_u16':
        return Ty('u16')
    if fname == 'cast_u32':
        return Ty('u32')
    if fname == 'cast_u64':
        return Ty('u64')
    if fname == 'cast_f32':
        return Ty('f32')
    if fname == 'cast_f64':
        return Ty('f64')
    if fname == 'buffer' or fname.startswith('buffer_'):
        bt: Ty = Ty('buffer')
        if fname == 'buffer_i8' or fname == 'buffer_u8':
            bt.bwidth = 1
        elif fname == 'buffer_i16' or fname == 'buffer_u16':
            bt.bwidth = 2
        elif fname == 'buffer_i32' or fname == 'buffer_u32' or fname == 'buffer_f32':
            bt.bwidth = 4
        elif fname == 'buffer_i64' or fname == 'buffer_u64' or fname == 'buffer_f64':
            bt.bwidth = 8
        return bt
    return t_unknown()


def _Checker_has_yield(self: Checker, st: Node) -> bool:
    if st.kind == 'FUNCDEF' or st.kind == 'LAMBDA':
        return False
    if st.kind == 'BIN' and (st.head == 'Yield' or st.head == 'YieldFrom'):
        return True
    for g in st.groups:
        for kid in g.kids:
            if self.has_yield(kid):
                return True
    for other in st.elsebody:
        if self.has_yield(other):
            return True
    for kid2 in st.kids:
        if self.has_yield(kid2):
            return True
    return False


# Track reachable successors: next statement (1), break (2), continue (4).
# Return and raise do not reach any of these successors.
def tc_flow_block(ck: Checker, body: list[Node]) -> int:
    exits: int = 1
    for st in body:
        if (exits & 1) == 0:
            break
        exits = (exits & 6) | tc_flow_node(ck, st)
    return exits


def tc_pattern_mask(p: Pat) -> int:
    if p.kind == 'wild' or p.kind == 'capture':
        return 7
    if p.kind == 'class' and p.name == 'object' and len(p.kids) == 0:
        return 7
    if p.kind == 'lit':
        if p.name == 'True':
            return 1
        if p.name == 'False':
            return 2
    mask: int = 0
    if p.kind == 'as' or p.kind == 'or':
        for child in p.kids:
            mask = mask | tc_pattern_mask(child)
    return mask


def tc_match_flow(ck: Checker, st: Node) -> int:
    required: int = 7
    if len(st.kids) > 0 and st.kids[0].head.startswith('Name('):
        if ck.find_var(harg(st.kids[0].head)).ty.k == 'bool':
            required = 3
    mask: int = 0
    exits: int = 0
    i: int = 0
    for arm in st.groups:
        exits = exits | tc_flow_block(ck, arm.kids)
        if st.labels[i] == 'no':
            try:
                p: Pat = PatParser(pat_tokens(st.patterns[i])).parse_pat()
                mask = mask | tc_pattern_mask(p)
            except ValueError:
                return exits | 1
            if (mask & required) == required:
                return exits
        i += 1
    return exits | 1


def tc_group(st: Node, label: str) -> list[Node]:
    for g in st.groups:
        if g.label == label:
            return g.kids
    return []


def tc_always(n: Node) -> bool:
    if n.head == 'Constant(True)':
        return True
    if not n.head.startswith('Constant(') or len(n.labels) > 0:
        return False
    digits: str = harg(n.head)
    if len(digits) == 0 or digits[0] == '0':
        return False
    for digit in digits:
        if digit < '0' or digit > '9':
            return False
    return True


def tc_nonempty(n: Node) -> bool:
    if n.kind == 'SEQ' and n.head in ('List', 'Tuple'):
        for item in n.kids:
            if item.head != 'Starred':
                return True
    if n.kind == 'CALL':
        fn: list[Node] = tc_group(n, 'func:')
        args: list[Node] = tc_group(n, 'args:')
        if len(fn) == 1 and fn[0].head == 'Name(range)' and len(args) == 1:
            return tc_always(args[0])
    return False


def tc_flow_node(ck: Checker, st: Node) -> int:
    k: str = st.kind
    if k == 'BIN' and st.head in ('Return', 'Raise'):
        return 0
    if k == 'LEAF':
        if st.head == 'Break':
            return 2
        if st.head == 'Continue':
            return 4
        return 1
    exits: int = 0
    if k == 'IF':
        always: bool = False
        for g in st.groups:
            if g.label == 'branch(test):':
                always = tc_always(g.kids[0])
            elif g.label == 'body:':
                exits = exits | tc_flow_block(ck, g.kids)
                if always:
                    return exits
        return exits | tc_flow_block(ck, tc_group(st, 'orelse:'))
    if k == 'MATCH':
        return tc_match_flow(ck, st)
    if k == 'WITH':
        return tc_flow_block(ck, tc_group(st, ''))
    if k == 'WHILE' or k == 'FOR':
        body: int = tc_flow_block(ck, tc_group(st, 'body:'))
        # Break bypasses else; exhaustion includes zero iterations.
        if (body & 2) != 0:
            exits = 1
        if k == 'WHILE' and tc_always(tc_group(st, 'cond:')[0]):
            return exits
        if k == 'FOR' and (body & 5) == 0 and tc_nonempty(tc_group(st, 'iter:')[0]):
            return exits
        return exits | tc_flow_block(ck, tc_group(st, 'orelse:'))
    if k == 'TRY':
        cleanup: int = tc_flow_block(ck, tc_group(st, 'finally:'))
        # An abrupt finally overrides even a pending return or break.
        if (cleanup & 1) == 0:
            return cleanup
        exits = tc_flow_block(ck, tc_group(st, 'body:'))
        if (exits & 1) != 0:
            exits = (exits & 6) | tc_flow_block(ck, st.elsebody)
        for handler in st.groups:
            if handler.label.startswith('except '):
                exits = exits | tc_flow_block(ck, handler.kids)
        return exits | (cleanup & 6)
    return 1


def _Checker_terminates(self: Checker, st: Node) -> int:
    return 1 - (tc_flow_node(self, st) & 1)


def tc_collect_nonlocals(stmts: list[Node], out: list[str]) -> None:
    for st in stmts:
        if st.kind == 'LEAF':
            if st.head.startswith('Nonlocal '):
                rest_nl: str = st.head[9:]
                for nn in rest_nl.split(' '):
                    if len(nn) > 0 and str_list_has(out, nn) == 0:
                        out.append(nn)
        elif st.kind == 'FUNCDEF' or st.kind == 'LAMBDA' or st.kind == 'CLASSDEF':
            continue
        else:
            for g in st.groups:
                tc_collect_nonlocals(g.kids, out)
            if len(st.kids) > 0:
                tc_collect_nonlocals(st.kids, out)


def _Checker_check_funcdef(self: Checker, st: Node) -> None:
    nm: str = strip_async_name(harg(st.head))
    sig: FuncSig = self.find_func(nm)
    if self.in_function > 0 or sig.name == '':
        sig = self.parse_sig(st)
    body: list[Node] = []
    for g in st.groups:
        if g.label == 'body:':
            body = g.kids
    saved_del: list[Var] = []
    si0: int = 0
    while si0 < len(self.scopes):
        for v0 in self.scopes[si0]:
            if v0.deleted == 1:
                v0.deleted = 0
                saved_del.append(v0)
        si0 += 1
    self.scopes.append([])
    self.in_function += 1
    old_depth: int = self.loop_depth
    self.loop_depth = 0
    old_sig: FuncSig = self.cur_sig
    old_has: int = self.has_cur_sig
    old_async: int = self.cur_async
    if st.head.endswith(' async'):
        self.cur_async = 1
    else:
        self.cur_async = 0
    self.cur_sig = sig
    self.has_cur_sig = 1
    i: int = 0
    while i < len(sig.pos_names):
        self.bind_param(sig.pos_names[i], sig.pos_tys[i])
        i += 1
    j: int = 0
    while j < len(sig.kw_names):
        self.bind_param(sig.kw_names[j], sig.kw_tys[j])
        j += 1
    for e in st.params.split(' '):
        if e.startswith('*') and len(e) > 1:
            if e.startswith('**'):
                self.bind_scope(e[2:], t_dict(t_unknown(), t_unknown()))
            else:
                self.bind_scope(e[1:], t_list(t_unknown()))
    self.collect_targets(body)
    nl_names: list[str] = []
    tc_collect_nonlocals(body, nl_names)
    if len(nl_names) > 0:
        # Keep nonlocal names in cur_scope synced with the outer Var so assignments
        # still check the outer declared type and int/float representation.
        cur_scope: list[Var] = self.scopes[len(self.scopes) - 1]
        ki: int = 0
        while ki < len(cur_scope):
            lv_nl: Var = cur_scope[ki]
            if str_list_has(nl_names, lv_nl.name) != 0:
                osi: int = len(self.scopes) - 2
                while osi >= 0:
                    ov_nl: Var = self.find_in(self.scopes[osi], lv_nl.name)
                    if ov_nl.name != '':
                        lv_nl.ty = ov_nl.ty
                        lv_nl.declared = ov_nl.declared
                        lv_nl.decl_ty = ov_nl.decl_ty
                        lv_nl.decl_line = ov_nl.decl_line
                        lv_nl.dynamic = ov_nl.dynamic
                        break
                    osi -= 1
            ki += 1
    self.check_block(body)
    if sig.has_ret == 1 and sig.ret.k != 'unknown' and sig.ret.k != 'none':
        if not self.has_yield_in(body) and tc_assignable(self.classes, sig.ret, Ty('none')) == 0:
            if (tc_flow_block(self, body) & 1) != 0:
                self.fail(sig.line, q(sig.name) + " may not return a value on all paths")
    self.scopes.pop()
    self.loop_depth = old_depth
    self.in_function -= 1
    for vr in saved_del:
        vr.deleted = 1
    self.cur_sig = old_sig
    self.has_cur_sig = old_has
    self.cur_async = old_async


def _Checker_check_classdef(self: Checker, st: Node) -> None:
    cname: str = harg(st.head)
    is_dc: int = 0
    for dec in st.decorators:
        if dec.kind == 'CALL':
            fn: Node = Node()
            for g in dec.groups:
                if g.label == 'func:' and len(g.kids) > 0:
                    fn = g.kids[0]
            if fn.kind == 'LEAF' and fn.head.startswith('Name('):
                if harg(fn.head) == 'dataclass':
                    is_dc = 1
                    for g2 in dec.groups:
                        if not g2.label.startswith('keyword '):
                            continue
                        opt: str = g2.label[8:len(g2.label) - 1]
                        vnode: Node = Node()
                        if len(g2.kids) > 0:
                            vnode = g2.kids[0]
                        if opt == 'order' or opt == 'kw_only' or opt == 'slots' or opt == 'unsafe_hash':
                            self.fail(st.line, "dataclass " + q(cname) + ": decorator option " + q(opt) + " is not supported (order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False) (lang-gaps v1)")
                        if opt == 'init' or opt == 'repr' or opt == 'eq':
                            if vnode.kind == 'LEAF' and vnode.head == 'Constant(False)':
                                self.fail(st.line, "dataclass " + q(cname) + ": decorator option " + q(opt + '=False') + " is not supported (order/kw_only/slots/unsafe_hash/init=False/repr=False/eq=False) (lang-gaps v1)")
                        if opt == 'frozen':
                            if vnode.kind != 'LEAF' or (vnode.head != 'Constant(True)' and vnode.head != 'Constant(False)'):
                                self.fail(st.line, "dataclass " + q(cname) + ": decorator option 'frozen' must be a bool literal (lang-gaps v1)")
        elif dec.kind == 'LEAF' and dec.head.startswith('Name('):
            if harg(dec.head) == 'dataclass':
                is_dc = 1
    body: list[Node] = []
    for gb in st.groups:
        if gb.label == 'body:':
            body = gb.kids
    if is_dc == 0:
        for bst in body:
            if bst.kind != 'FUNCDEF':
                continue
            decorated: int = 0
            if len(bst.groups) > 0 and bst.groups[0].label == 'decorator:':
                decorated = 1
            if decorated == 1:
                continue
            msig: FuncSig = self.parse_sig(bst)
            if len(msig.pos_names) == 0 or msig.pos_names[0] != 'self':
                self.fail(bst.line, q(msig.name) + " must take 'self' as first parameter")
        self.check_class_body_order(body)
        self.check_dunder_returns(body)
        return
    if len(st.kids) > 0:
        self.fail(st.line, "dataclass " + q(cname) + ": dataclass inheritance is not supported (lang-gaps v1)")
    seen_default: int = 0
    for bst2 in body:
        if bst2.kind != 'LABELED' or bst2.head != 'AnnAssign':
            continue
        fname: str = ''
        fval: Node = Node()
        has_val: int = 0
        for g3 in bst2.groups:
            if g3.label == 'target:' and len(g3.kids) > 0:
                tn: Node = g3.kids[0]
                if tn.kind == 'LEAF' and tn.head.startswith('Name('):
                    fname = harg(tn.head)
            elif g3.label == 'value:' and len(g3.kids) > 0:
                fval = g3.kids[0]
                has_val = 1
        if has_val == 0:
            if seen_default == 1:
                self.fail(st.line, "dataclass " + q(cname) + ": non-default argument " + q(fname) + " follows default argument (lang-gaps v1)")
            continue
        seen_default = 1
        is_mut: int = 0
        if fval.kind == 'SEQ' and (fval.head == 'List' or fval.head == 'Set'):
            is_mut = 1
        if fval.kind == 'LABELED' and fval.head == 'Dict':
            is_mut = 1
        if fval.kind == 'BIN' and fval.head == 'BinOp(**)':
            if len(fval.kids) > 1:
                expn: Node = fval.kids[1]
                if expn.kind == 'LEAF' and expn.head.startswith('Constant('):
                    expv: int = 0
                    eok: int = 1
                    for ec in harg(expn.head):
                        if ec < '0' or ec > '9':
                            eok = 0
                            break
                        expv = expv * 10 + ord(ec) - 48
                    if eok == 1 and expv >= 64:
                        self.fail(st.line, "dataclass " + q(cname) + ": non-literal default for field " + q(fname) + " (lang-gaps v1)")
        if fval.kind == 'CALL':
            ffn: Node = Node()
            for g4 in fval.groups:
                if g4.label == 'func:' and len(g4.kids) > 0:
                    ffn = g4.kids[0]
            ffc: str = ''
            if ffn.kind == 'LEAF' and ffn.head.startswith('Name('):
                ffc = harg(ffn.head)
            if ffc == 'list' or ffc == 'dict' or ffc == 'set' or ffc == 'bytearray':
                is_mut = 1
            elif ffc == 'field':
                for g5 in fval.groups:
                    if g5.label == 'args:' and len(g5.kids) > 0:
                        self.fail(st.line, "dataclass " + q(cname) + ": dataclasses.field() positional arguments are not supported in v1 (lang-gaps v1)")
                    if g5.label.startswith('keyword '):
                        opt5: str = g5.label[8:len(g5.label) - 1]
                        if opt5 == 'kw_only':
                            self.fail(st.line, "dataclass " + q(cname) + ": dataclasses.field() option 'kw_only' is not supported in v1 (lang-gaps v1)")
                        elif opt5 != 'default' and opt5 != 'default_factory':
                            self.fail(st.line, "dataclass " + q(cname) + ": dataclasses.field() option " + q(opt5) + " is not supported in v1 (lang-gaps v1)")
            else:
                self.fail(st.line, "dataclass " + q(cname) + ": non-literal default for field " + q(fname) + " (lang-gaps v1)")
        if is_mut == 1:
            self.fail(st.line, "dataclass " + q(cname) + ": mutable default for field " + q(fname) + " (use dataclasses.field(default_factory=...)) (lang-gaps v1)")

def _Checker_check_class_body_order(self: Checker, body: list[Node]) -> None:
    local: list[str] = []
    for bst in body:
        if bst.kind == 'FUNCDEF':
            local.append(strip_async_name(harg(bst.head)))
            continue
        if bst.kind == 'CLASSDEF' or bst.kind == 'STRUCTDEF':
            local.append(harg(bst.head))
            continue
        if bst.kind == 'LABELED':
            h: str = bst.head
            if h == 'Assign' or h == 'AnnAssign' or h.startswith('AugAssign('):
                for g in bst.groups:
                    if g.label == 'value:':
                        for kid in g.kids:
                            self.check_order_names(kid, local, bst.line)
                    elif g.label == 'target:':
                        for tk in g.kids:
                            nms: list[str] = []
                            self.target_names(tk, nms)
                            for nm in nms:
                                if not str_list_has(local, nm):
                                    local.append(nm)
            continue


def _Checker_check_order_names(self: Checker, n: Node, local: list[str], line: int) -> None:
    if n.kind == 'LAMBDA' or n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF':
        return
    if n.kind == 'LEAF' and n.head.startswith('Name('):
        nm: str = harg(n.head)
        if str_list_has(local, nm):
            return
        if str_list_has(self.builtins, nm):
            return
        if str_list_has(self.specials, nm):
            return
        if self.star_import == 1:
            return
        v: Var = self.find_var(nm)
        if v.name != '':
            return
        self.fail(line, "undefined name " + q(nm))
        return
    for g in n.groups:
        for kid in g.kids:
            self.check_order_names(kid, local, line)
    for kid2 in n.kids:
        self.check_order_names(kid2, local, line)


def _Checker_check_dunder_returns(self: Checker, body: list[Node]) -> None:
    for bst in body:
        if bst.kind != 'FUNCDEF':
            continue
        nm: str = strip_async_name(harg(bst.head))
        want: str = ''
        if nm == '__len__' or nm == '__hash__' or nm == '__index__':
            want = 'int'
        elif nm == '__str__' or nm == '__repr__':
            want = 'str'
        elif nm == '__bool__' or nm == '__eq__':
            want = 'bool'
        if want == '':
            continue
        sig: FuncSig = self.parse_sig(bst)
        self.scopes.append([])
        self.lenient_undef += 1
        i: int = 0
        while i < len(sig.pos_names):
            self.bind_param(sig.pos_names[i], t_unknown())
            i += 1
        j: int = 0
        while j < len(sig.kw_names):
            self.bind_param(sig.kw_names[j], t_unknown())
            j += 1
        for g in bst.groups:
            if g.label == 'body:':
                for stb in g.kids:
                    self.scan_return_node(stb, want, bst.line)
        self.lenient_undef -= 1
        self.scopes.pop()


def _Checker_scan_return_node(self: Checker, n: Node, want: str, dline: int) -> None:
    if n.kind == 'FUNCDEF' or n.kind == 'CLASSDEF' or n.kind == 'LAMBDA':
        return
    if n.kind == 'BIN' and n.head == 'Return':
        if len(n.kids) > 0:
            vty: Ty = self.expr_ty(n.kids[0])
            if vty.k != 'unknown' and vty.k != 'none' and tc_assignable(self.classes, Ty(want), vty) == 0:
                # Report on the def line (f.line), not the return line.
                self.fail(dline, "dunder return value must be '" + want + "'")
        return
    for g in n.groups:
        for kid in g.kids:
            self.scan_return_node(kid, want, dline)
    for kid2 in n.kids:
        self.scan_return_node(kid2, want, dline)


def _Checker_has_yield_in(self: Checker, stmts: list[Node]) -> bool:
    for st in stmts:
        if self.has_yield(st):
            return True
    return False




def q(s: str) -> str:
    return chr(39) + s + chr(39)


def normalize_src(src: str) -> str:
    s: str = src
    if len(s) > 0 and ord(s[0]) == 65279:
        s = s[1:]
    if s.find(chr(13)) < 0:
        return s
    pieces: list[str] = []
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if ord(c) == 13:
            pieces.append(chr(10))
            if i + 1 < len(s) and ord(s[i + 1]) == 10:
                i += 1
        else:
            pieces.append(c)
        i += 1
    return ''.join(pieces)


def run_main() -> int:
    args: list[str] = sys.argv
    if len(args) < 2:
        return 2
    path: str = args[1]
    try:
        f = open(path, 'r')
        src: str = f.read()
        f.close()
    except OSError as e:
        sys.stderr.write(path + ": cannot read file" + chr(10))
        return 2
    src = normalize_src(src)
    toks: list[Tok] = []
    parser: Parser = Parser(toks)
    mod: Node = Node()
    try:
        toks = Lexer(src).run()
        parser = Parser(toks)
        mod = parser.parse()
    except ValueError as e2:
        eline: int = 1
        if parser.err_line > 0:
            eline = parser.err_line
        sys.stderr.write(path + ":" + str(eline) + ":1: error: " + str(e2) + chr(10))
        sys.stderr.write("1 error" + chr(10))
        return 1
    ck: Checker = Checker(path)
    try:
        ck.check_module(mod)
    except ValueError as e3:
        if ck.err_seen == 0:
            sys.stderr.write(path + ":1:1: error: internal: " + str(e3) + chr(10))
            sys.stderr.write("1 error" + chr(10))
            return 1
    if ck.err_seen == 1:
        sys.stderr.write(path + ":" + str(ck.err_line) + ":1: error: " + ck.err_msg + chr(10))
        sys.stderr.write("1 error" + chr(10))
        return 1
    sys.stdout.write("ok: " + path + chr(10))
    return 0


def main() -> int:
    try:
        return run_main()
    except ValueError as e:
        sys.stderr.write(str(e) + chr(10))
        return 1
    except OSError as e2:
        sys.stderr.write(str(e2) + chr(10))
        return 1


if __name__ == '__main__':
    sys.exit(main())
