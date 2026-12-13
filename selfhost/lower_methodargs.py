# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_methodargs.py —— R63 T-COV B12：类方法/构造 ABI 实参绑定
# （默认值 / 仅关键字形参 / *args / **kwargs；stage0 src/lower/call.cpp bind_args 口径）。
# 顺序契约：lower_itertools.py → lower_methodargs.py → lower_expr.py。方法 call_sig
# 不含 self/cls（stage0 method.cpp: bind_args(c, m->call_sig) 后再由 vcall/direct 补
# receiver），所以这里的 ABI 元信息一律跳过第 0 个形参。
# ── R43-SPLIT-HEADER 结束 ──
def meth_meta(b: Node) -> list[int]:
    # [npos, nkw, has_vararg, has_kwarg, 每个 pos/kwonly 形参的默认值标记...]；
    # 口径 = lower_decl.abi_param_meta，但跳过第 0 参（self/cls）。
    npos: int = 0
    nkw: int = 0
    hv: int = 0
    hk: int = 0
    i: int = 1
    while i < len(b.args_info):
        a: ArgRec = b.args_info[i]
        if a.kind == "posonly" or a.kind == "arg":
            npos += 1
        elif a.kind == "kwonly":
            nkw += 1
        elif a.kind == "vararg":
            hv = 1
        elif a.kind == "kwarg":
            hk = 1
        i += 1
    out: list[int] = [npos, nkw, hv, hk]
    # R73 B12：**合成的 FUNCDEF**（@dataclass 注入的 __init__/__repr__/__eq__）
    # 由 desugar 直接构造，没有 parser 产出的 labels（'pos'/'posd'/... 标记）。
    # 不补标记时，带字段默认值的 dataclass 构造在调用点被误判为「无默认值」
    # 而报 constructor argument count mismatch。按 stage0 合成形态补：位置
    # 形参里**尾随 len(defaults)** 个带默认值；kwonly 里尾随 len(kw_defaults)
    # 个带默认值（与 parser 的 'posd'/'kwd' 同口径）。
    npos_def: int = len(b.defaults)
    if npos_def > npos:
        npos_def = npos
    nkw_def: int = len(b.kw_defaults)
    if nkw_def > nkw:
        nkw_def = nkw
    pos_seen: int = 0
    kw_seen: int = 0
    i = 1
    while i < len(b.args_info):
        a = b.args_info[i]
        kind: str = ""
        if i < len(b.labels):
            kind = b.labels[i]
        elif a.kind == "posonly" or a.kind == "arg":
            if pos_seen >= npos - npos_def:
                kind = "posd"
            pos_seen += 1
        elif a.kind == "kwonly":
            if kw_seen >= nkw - nkw_def:
                kind = "kwd"
            kw_seen += 1
        if a.kind == "posonly" or a.kind == "arg":
            out.append(1 if kind == "posd" else 0)
        elif a.kind == "kwonly":
            out.append(1 if kind == "kwd" else 0)
        i += 1
    return out

def meth_simple(meta: list[int]) -> int:
    # 无关键字/默认值/变长形参 → 调用点走旧的逐位实参路径（IR 逐字节不变）。
    if meta[1] != 0 or meta[2] != 0 or meta[3] != 0:
        return 0
    i: int = 4
    while i < len(meta):
        if meta[i] == 1:
            return 0
        i += 1
    return 1


def meth_meta_self(meta: list[int]) -> list[int]:
    # 显式未绑定调用 C.m(obj, ...) 的 bind_args 口径：self 是第 0 个普通位置
    # 形参（stage0 用 m->sig 而非 m->call_sig），其余元信息原样后移。
    out: list[int] = [meta[0] + 1, meta[1], meta[2], meta[3], 0]
    i: int = 4
    while i < len(meta):
        out.append(meta[i])
        i += 1
    return out


def meth_fty(want: list[str], meta: list[int], ret: str) -> str:
    # 构造包装函数的全局类型文本（stage0 type_name 口径：call_sig 的
    # func(...) -> R，位置形参带 =? 默认标记、kwonly 前插 *、*args/**kwargs）。
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    s: str = "func("
    first: int = 1
    i: int = 0
    while i < npos:
        if first == 0:
            s += ", "
        s += want[i]
        if meta[4 + i] == 1:
            s += "=?"
        first = 0
        i += 1
    if nkw > 0:
        if first == 0:
            s += ", "
        s += "*"
        first = 0
        i = 0
        while i < nkw:
            s += ", "
            s += want[npos + i]
            if meta[4 + npos + i] == 1:
                s += "=?"
            i += 1
    if hv == 1:
        if first == 0:
            s += ", "
        s += "*"
        s += list_inner_ty(want[npos + nkw])
        first = 0
    if hk == 1:
        if first == 0:
            s += ", "
        s += "**"
        s += dict_inner_ty(want[npos + nkw + hv])
    s += ") -> "
    s += ret
    return s

def meth_default_node(b: Node, meta: list[int], idx: int) -> Node:
    # idx = 跳过 self 后的 ABI 形参下标（pos 在前、kwonly 在后）。
    if meta[4 + idx] == 0:
        return Node()
    npos: int = meta[0]
    if idx < npos:
        nd: int = len(b.defaults)
        di: int = idx - (npos - nd)
        if di < 0 or di >= nd:
            return Node()
        return b.defaults[di]
    kj: int = idx - npos
    cnt: int = 0
    ki: int = 0
    while ki < kj:
        if meta[4 + npos + ki] == 1:
            cnt += 1
        ki += 1
    if cnt < len(b.kw_defaults):
        return b.kw_defaults[cnt]
    return Node()

def meth_nposonly(b: Node, skip: int) -> int:
    # 前 skip 个形参之后的 posonly 个数（stage0 bind_args 的关键字只绑到
    # n_posonly..npos 与 kwonly；posonly 形参不接受关键字）。
    n: int = 0
    i: int = skip
    while i < len(b.args_info):
        if b.args_info[i].kind == "posonly":
            n += 1
        i += 1
    return n


def meth_bind_args(m: IrMod, f: IrFn, env: Env, n: Node, want: list[str],
                   pnames: list[str], meta: list[int], defn: Node,
                   np_sk: int) -> list[int]:
    # stage0 bind_args 的方法子集：位置实参按序、关键字按名绑到 pos/kwonly、
    # 缺失项补默认值、逐项 coerce 到形参类型，*args 打包 list、**kwargs 打包 dict。
    # 返回 ABI 实参表（不含 receiver；调用方把 receiver/obj 放在最前）。
    npos: int = meta[0]
    nkw: int = meta[1]
    hv: int = meta[2]
    hk: int = meta[3]
    nb: int = npos + nkw
    bound: list[int] = []
    bty: list[str] = []
    i: int = 0
    while i < nb:
        bound.append(-1)
        bty.append("")
        i += 1
    vty: str = ""
    lty: str = ""
    vk: int = 0
    vlist: int = -1
    if hv == 1:
        lty = want[npos + nkw]
        vty = list_inner_ty(lty)
        if vty == "":
            vty = "unknown"
        vk = list_kind_filled_ty(lty)
    kdty: str = ""
    kwty: str = ""
    kown: int = 0
    kwd: int = -1
    if hk == 1:
        kdty = want[npos + nkw + hv]
        din: str = dict_inner_ty(kdty)
        p: int = din.find(", ")
        if p >= 0:
            kwty = din[p + 2:len(din)]
        else:
            kwty = "unknown"
        kown = own_kind_of(kwty)
    args: list[Node] = maybe_grp(n, "args:")
    pos_i: int = 0
    i = 0
    while i < len(args):
        a: Node = args[i]
        if a.kind == "BIN" and a.head == "Starred":
            unsup("method call with *args expansion")
        if pos_i < npos:
            expw: str = m.expect
            m.expect = want[pos_i]
            aty: str = expr_type(m, env, a)
            av: int = -1
            if want[pos_i] == "big":
                aty = "big"
                av = gen_big_value(m, f, env, a)
            else:
                av = gen_expr(m, f, env, a)
            m.expect = expw
            bound[pos_i] = av
            bty[pos_i] = aty
            pos_i += 1
        elif hv == 1:
            aty = expr_type(m, env, a)
            expv: str = m.expect
            m.expect = vty
            av = gen_expr(m, f, env, a)
            m.expect = expv
            if vlist < 0:
                z0: int = e_const_int(m, f, 0)
                zk: int = e_const_int(m, f, vk)
                vlist = e_call_rt(m, f, "pa_list_new", lty, [z0, zk])
                rc_temp_push(m, f, vlist)
            av = coerce(m, f, av, aty, vty)
            atye: str = aty
            if aty == IR_FLOAT and vty == "unknown":
                atye = "unknown"
            elif aty == IR_INT and vty == IR_FLOAT:
                atye = IR_FLOAT
            retain_elem_kind(m, f, av, vk, atye)
            harg: int = e_const_int(m, f, heap_arg_of(vty))
            e_call_rt_void(m, f, "pa_list_append", [vlist, av, harg])
            pos_i += 1
        else:
            unsup("too many positional arguments")
        i += 1
    i = 0
    while i < len(n.groups):
        g: Group = n.groups[i]
        lab: str = g.label
        if lab[0:8] != "keyword " or lab == "args:":
            i += 1
            continue
        if lab == "keyword **:":
            unsup("dynamic call **kwargs")
        knm: str = lab[8:len(lab) - 1]
        kval: Node = g.kids[0]
        ki: int = -1
        j: int = np_sk
        while j < nb:
            if pnames[j] == knm:
                ki = j
                break
            j += 1
        if ki >= 0:
            if bound[ki] != -1:
                unsup("got multiple values for argument '" + knm + "'")
            bty[ki] = expr_type(m, env, kval)
            bound[ki] = gen_expr(m, f, env, kval)
        elif hk == 1:
            if kwd < 0:
                d1: int = e_const_int(m, f, 1)
                d2: int = e_const_int(m, f, 1)
                d3: int = e_const_int(m, f, kown)
                dm1: int = e_const_int(m, f, -1)
                dm2: int = e_const_int(m, f, -1)
                kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1, d2, d3, dm1, dm2])
                rc_temp_push(m, f, kwd)
            kty: str = expr_type(m, env, kval)
            kv: int = gen_expr(m, f, env, kval)
            kv = coerce(m, f, kv, kty, kwty)
            retain_elem_kind(m, f, kv, kown, kwty)
            kstr: int = e_const_str(m, f, intern_str(m, knm))
            e_call_rt_void(m, f, "pa_dict_set", [kwd, kstr, kv])
        else:
            unsup("unexpected keyword argument '" + knm + "'")
        i += 1
    i = 0
    while i < nb:
        if bound[i] == -1:
            dn: Node = meth_default_node(defn, meta, i)
            if dn.kind == "":
                unsup("missing required argument '" + pnames[i] + "'")
            # stage0 bind_args 用调用点行号（c.line）发默认值常量；默认表达式
            # 节点自身的行号是 def 行，这里临时对齐到调用点（IR 文本逐字节）。
            dn.line = n.line
            bty[i] = expr_type(m, env, dn)
            bound[i] = gen_expr(m, f, env, dn)
        i += 1
    argvs: list[int] = []
    i = 0
    while i < nb:
        # R74 模块链：容器元素域不同的实参先 promote_container（stage0 同序）。
        bound[i] = bind_coerce_ty(m, f, bound[i], bty[i], want[i])
        argvs.append(bound[i])
        i += 1
    if hv == 1:
        if vlist < 0:
            z1: int = e_const_int(m, f, 0)
            zk2: int = e_const_int(m, f, vk)
            vlist = e_call_rt(m, f, "pa_list_new", lty, [z1, zk2])
            rc_temp_push(m, f, vlist)
        argvs.append(vlist)
    if hk == 1:
        if kwd < 0:
            d1b: int = e_const_int(m, f, 1)
            d2b: int = e_const_int(m, f, 1)
            d3b: int = e_const_int(m, f, kown)
            dm1b: int = e_const_int(m, f, -1)
            dm2b: int = e_const_int(m, f, -1)
            kwd = e_call_rt(m, f, "pa_dict_new", kdty, [d1b, d2b, d3b, dm1b, dm2b])
            rc_temp_push(m, f, kwd)
        argvs.append(kwd)
    return argvs

def meth_ptlist(cn: str, mn: str, b: Node, pn: list[str], dc_synth: int) -> list[str]:
    # 方法完整 ABI 形参类型表（含 self/cls；*args → list[T]、**kwargs →
    # dict[str,T]；缺注解记 "" 待推断，合成 __eq__ 第二参按 unknown）。
    pt: list[str] = []
    k: int = 0
    while k < len(b.args_info):
        a: ArgRec = b.args_info[k]
        ctx2: str = "param " + cn + "." + mn + "." + pn[k]
        if k == 0:
            pt.append(cn)
        elif dc_synth == 1:
            pt.append("unknown")
        elif a.kind == "vararg":
            t: str = "unknown"
            if a.ann.kind != "":
                t = cls_ann_ty(a.ann, ctx2)
                if t == "":
                    t = "unknown"
            pt.append("list[" + t + "]")
        elif a.kind == "kwarg":
            t = "unknown"
            if a.ann.kind != "":
                t = cls_ann_ty(a.ann, ctx2)
                if t == "":
                    t = "unknown"
            pt.append("dict[str, " + t + "]")
        else:
            pt.append(cls_ann_ty(a.ann, ctx2))
        k += 1
    return pt


def is_class_factory_method(fn: Node) -> int:
    decs: list[Node] = grp_all(fn, "decorator:")
    if len(decs) == 1 and decs[0].head == "Name(classmethod)":
        return 1
    return 0


def method_payload(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int) -> list[int]:
    # 绑定调用者给出的参数，跳过接收者；保留默认值和仅关键字参数。
    owner: Cls = CLASSES[ci.lk_owner[mi]]
    j: int = ci.lk_own[mi]
    fn: Node = owner.method_defs[j]
    want: list[str] = []
    names: list[str] = []
    k: int = 1
    while k < len(ci.lk_pnames[mi]):
        names.append(ci.lk_pnames[mi][k])
        want.append(ci.lk_ptys[mi][k])
        k += 1
    return meth_bind_args(m, f, env, n, want, names, owner.method_meta[j], fn, meth_nposonly(fn, 1))


def call_class_method(m: IrMod, f: IrFn, env: Env, n: Node, receiver: Node, ci: Cls, mi: int) -> int:
    # 类名调用传实际类对象。它不是普通未绑定 C.m(self, ...) 的第一个实参。
    if receiver.head != "Name(" + ci.name + ")" or fn_slot_find(f, ci.name) >= 0:
        unsup("classmethod requires a class receiver")
    owner: Cls = CLASSES[ci.lk_owner[mi]]
    fi: int = owner.method_fidx[ci.lk_own[mi]]
    if fi < 0:
        unsup("classmethod called before definition")
    receiver_v: int = gen_expr(m, f, env, receiver)
    if fn_vty(f, receiver_v) != "type[" + ci.name + "]":
        unsup("shadowed classmethod receiver")
    argv: list[int] = [receiver_v]
    for av in method_payload(m, f, env, n, ci, mi):
        argv.append(av)
    rt: str = ci.lk_rets[mi]
    result: int = e_call_direct(m, f, fi, rt, argv)
    rc_method_result(m, f, result, rt)
    return result


def meth_ctor_abi(m: IrMod, f: IrFn, env: Env, n: Node, ci: Cls, mi: int,
                  obj: int) -> None:
    # __init__ 带默认值/仅关键字/*args/**kwargs 的构造实参绑定（stage0
    # lower_construct：obj.new/字段默认值之后 bind_args，再补 obj 调用）。
    argv: list[int] = [obj]
    avs: list[int] = method_payload(m, f, env, n, ci, mi)
    k = 0
    while k < len(avs):
        argv.append(avs[k])
        k += 1
    if ci.init_fidx >= 0:
        e_call_direct(m, f, ci.init_fidx, ci.lk_rets[mi], argv)
    else:
        e_vcall(m, f, ci.init_slot, ci.lk_rets[mi], argv)


def meth_call_abi(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, ci: Cls,
                  mi: int) -> int:
    # 非简单方法调用：显式未绑定 C.m(obj, ...)（m->sig 含 self，直调槽实现）
    # 与普通实例调用的 bind_args 绑定（receiver 先求值，再位置/关键字/默认值）。
    own_c: int = ci.lk_owner[mi]
    own_j: int = ci.lk_own[mi]
    oci: Cls = CLASSES[own_c]
    rk0: list[Node] = fn0.kids
    explicit_cls: int = 0
    if len(rk0) >= 1 and rk0[0].kind == "LEAF" and rk0[0].head[0:5] == "Name(":
        if cls_find(head_args(rk0[0].head)) >= 0:
            explicit_cls = 1
    argv: list[int] = []
    if explicit_cls == 1:
        mfull: list[int] = meth_meta_self(oci.method_meta[own_j])
        argv = meth_bind_args(m, f, env, n, ci.lk_ptys[mi], ci.lk_pnames[mi],
                              mfull, oci.method_defs[own_j],
                              meth_nposonly(oci.method_defs[own_j], 0))
    else:
        recv0: int = gen_expr(m, f, env, fn0.kids[0])
        avs: list[int] = method_payload(m, f, env, n, ci, mi)
        argv.append(recv0)
        k = 0
        while k < len(avs):
            argv.append(avs[k])
            k += 1
    rty: str = ci.lk_rets[mi]
    slot: int = ci.lk_slots[mi]
    fidx: int = -1
    if slot >= 0 and slot < len(ci.vtable):
        fidx = ci.vtable[slot]
    if explicit_cls == 1:
        if fidx < 0:
            unsup("explicit method call on uncompiled method")
        res: int = e_call_direct(m, f, fidx, rty, argv)
    elif cls_sealed(ci) == 1 and fidx >= 0:
        res = e_call_direct(m, f, fidx, rty, argv)
    else:
        res = e_vcall(m, f, slot, rty, argv)
    rc_method_result(m, f, res, rty)
    return res
