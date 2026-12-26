# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_match.py ——模式解析、分支与捕获。
# 顺序契约：lower_vthread.py → lower_match.py → lower_pymod.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接。
# ── R43-SPLIT-HEADER 结束 ──

# ── match/case 模式文本 → 模式树（Pattern 面）──
# parser.parse_match 把每个 case 的模式 token 文本用空格拼进 Node.patterns（
# 起字符串/字节字面量按带引号形式保存，见 parser_parse.pat_tok_text）。这里把该
# 文本重新 lex 成模式树；字面量/值模式保留**可再解析的表达式源文本**（lit 字
# 段），降级期用 parse_source 合成表达式后复用既有常量/值降级（不重复实现
# const.big / 复数 / 负大字面量的发射口径）。与 typecheck 的 PatParser 独立：
# PatParser 只做语义检查并丢弃字面量值，无法用于降级。
class MPat:
    kind: str
    name: str
    kids: list[MPat]
    keys: list[str]
    npos: int
    lit: str
    star: int
    def __init__(self) -> None:
        self.kind = ''
        self.name = ''
        self.kids = []
        self.keys = []
        self.npos = 0
        self.lit = ''
        self.star = -1

class MatchCursor:
    def __init__(self) -> None:
        self.tokens: list[Tok] = []
        self.pos: int = 0



def mt_cur(cursor: MatchCursor) -> Tok:
    p: int = cursor.pos
    if p < len(cursor.tokens):
        return cursor.tokens[p]
    t: Tok = Tok()
    t.kind = 'END'
    return t

def mt_pk(cursor: MatchCursor, off: int) -> Tok:
    p: int = cursor.pos + off
    if p < len(cursor.tokens):
        return cursor.tokens[p]
    t: Tok = Tok()
    t.kind = 'END'
    return t

def mt_at(cursor: MatchCursor, kind: str) -> bool:
    return mt_cur(cursor).kind == kind

def mt_adv(cursor: MatchCursor) -> Tok:
    t: Tok = mt_cur(cursor)
    cursor.pos += 1
    return t

def mt_eat(cursor: MatchCursor, kind: str) -> bool:
    if mt_at(cursor, kind):
        mt_adv(cursor)
        return True
    return False

def mt_num_kind(k: str) -> bool:
    if k in ('INT', 'INTU64', 'INTBIG', 'FLOAT'):
        return True
    return k == 'COMPLEX'

def mt_tok_src(t: Tok) -> str:
    # 模式 token → 可再解析的源文本。字符串类字面量必须重新加引号（Lexer 的
    # Tok.text 是去引号后的正文）；f/t 字符串不是合法模式字面量，显式拒绝。
    k: str = t.kind
    if k == 'STRING':
        return quote_str(t.text)
    if k == 'BYTES':
        return 'b' + quote_bytes(t.text)
    if k in ('FSTRING', 'TSTRING'):
        raise ValueError('f-string pattern not supported')
    if len(t.text) > 0:
        return t.text
    return t.kind

def mt_parse_pat(cursor: MatchCursor) -> MPat:
    p: MPat = mt_parse_or(cursor)
    if mt_at(cursor, 'as'):
        mt_adv(cursor)
        nm: str = mt_adv(cursor).text
        a: MPat = MPat()
        a.kind = 'as'
        a.name = nm
        a.kids.append(p)
        return a
    return p

def mt_parse_or(cursor: MatchCursor) -> MPat:
    p: MPat = mt_parse_closed(cursor)
    if not mt_at(cursor, '|'):
        return p
    alts: list[MPat] = [p]
    while mt_eat(cursor, '|'):
        alts.append(mt_parse_closed(cursor))
    o: MPat = MPat()
    o.kind = 'or'
    o.kids = alts
    return o

def mt_parse_closed(cursor: MatchCursor) -> MPat:
    t: Tok = mt_cur(cursor)
    k: str = t.kind
    if k == '[':
        return mt_parse_seq(cursor, ']')
    if k == '(':
        return mt_parse_seq(cursor, ')')
    if k == '{':
        return mt_parse_map(cursor)
    if k == '*':
        mt_adv(cursor)
        s: MPat = MPat()
        s.kind = 'star'
        s.name = mt_adv(cursor).text
        return s
    if k == '**':
        mt_adv(cursor)
        d: MPat = MPat()
        d.kind = 'dstar'
        d.name = mt_adv(cursor).text
        return d
    if k in ('-', '+'):
        mt_adv(cursor)
        inner: MPat = mt_parse_closed(cursor)
        if inner.kind != 'lit':
            raise ValueError('bad signed pattern')
        inner.lit = k + ' ' + inner.lit
        return inner
    if mt_num_kind(k):
        mt_adv(cursor)
        p: MPat = MPat()
        p.kind = 'lit'
        p.lit = mt_tok_src(t)
        # 复数模式：NUMBER (+|-) IMAG（表达式文本交给 parse_source 求值）
        while (mt_at(cursor, '+') or mt_at(cursor, '-')) and mt_num_kind(mt_pk(cursor, 1).kind):
            op: str = mt_adv(cursor).kind
            nt: Tok = mt_adv(cursor)
            p.lit = p.lit + ' ' + op + ' ' + mt_tok_src(nt)
        return p
    if k in ('STRING', 'BYTES'):
        mt_adv(cursor)
        p2: MPat = MPat()
        p2.kind = 'lit'
        p2.lit = mt_tok_src(t)
        return p2
    if k in ('FSTRING', 'TSTRING'):
        raise ValueError('f-string pattern not supported')
    if k in ('True', 'False', 'None'):
        mt_adv(cursor)
        p3: MPat = MPat()
        p3.kind = 'lit'
        p3.lit = k
        return p3
    if k == 'NAME':
        nm: str = mt_adv(cursor).text
        if mt_at(cursor, '.'):
            while mt_eat(cursor, '.'):
                nm = nm + '.' + mt_adv(cursor).text
            if mt_at(cursor, '('):
                return mt_parse_class(cursor, nm)
            pv: MPat = MPat()
            pv.kind = 'value'
            pv.lit = nm
            return pv
        if mt_at(cursor, '('):
            return mt_parse_class(cursor, nm)
        pc: MPat = MPat()
        if nm == '_':
            pc.kind = 'wild'
        else:
            pc.kind = 'capture'
            pc.name = nm
        return pc
    raise ValueError('unexpected token in pattern: ' + k)

def mt_parse_seq(cursor: MatchCursor, close: str) -> MPat:
    mt_adv(cursor)
    p: MPat = MPat()
    p.kind = 'seq'
    trailing: bool = False
    count: int = 0
    while not mt_at(cursor, close):
        if mt_at(cursor, 'END'):
            raise ValueError('unterminated sequence pattern')
        kid: MPat = mt_parse_pat(cursor)
        if kid.kind == 'star':
            if p.star >= 0:
                raise ValueError('multiple stars in sequence pattern')
            p.star = len(p.kids)
        elif kid.kind == 'dstar':
            raise ValueError('** in sequence pattern')
        p.kids.append(kid)
        count += 1
        if mt_eat(cursor, ','):
            trailing = True
            continue
        trailing = False
        break
    if not mt_at(cursor, close):
        raise ValueError('unterminated sequence pattern')
    mt_adv(cursor)
    if close == ')' and count == 1 and not trailing:
        return p.kids[0]
    return p

def mt_parse_map(cursor: MatchCursor) -> MPat:
    mt_adv(cursor)
    p: MPat = MPat()
    p.kind = 'map'
    while not mt_at(cursor, '}'):
        if mt_at(cursor, 'END'):
            raise ValueError('unterminated mapping pattern')
        if mt_at(cursor, '**'):
            mt_adv(cursor)
            p.name = mt_adv(cursor).text
        else:
            key: str = ''
            depth: int = 0
            while True:
                kk: str = mt_cur(cursor).kind
                if depth == 0 and kk == ':':
                    break
                if kk == 'END':
                    raise ValueError('bad mapping key')
                if kk in ('(', '[', '{'):
                    depth += 1
                elif kk in (')', ']', '}'):
                    depth -= 1
                kt: Tok = mt_adv(cursor)
                if len(key) > 0:
                    key = key + ' '
                key = key + mt_tok_src(kt)
            mt_adv(cursor)
            p.keys.append(key)
            p.kids.append(mt_parse_pat(cursor))
        if not mt_eat(cursor, ','):
            break
    if not mt_at(cursor, '}'):
        raise ValueError('unterminated mapping pattern')
    mt_adv(cursor)
    return p

def mt_parse_class(cursor: MatchCursor, nm: str) -> MPat:
    mt_adv(cursor)
    p: MPat = MPat()
    p.kind = 'class'
    p.name = nm
    while not mt_at(cursor, ')'):
        if mt_at(cursor, 'END'):
            raise ValueError('unterminated class pattern')
        if mt_cur(cursor).kind == 'NAME' and mt_pk(cursor, 1).kind == '=':
            an: str = mt_adv(cursor).text
            mt_adv(cursor)
            p.keys.append(an)
            p.kids.append(mt_parse_pat(cursor))
        else:
            p.kids.append(mt_parse_pat(cursor))
            p.npos += 1
        if not mt_eat(cursor, ','):
            break
    if not mt_at(cursor, ')'):
        raise ValueError('unterminated class pattern')
    mt_adv(cursor)
    return p

def mt_parse_pattern(text: str) -> MPat:
    cursor: MatchCursor = MatchCursor()
    # 轻量 compiler 不含 typecheck；直接消费公共词法器的单行模式。
    for tok in Lexer(text + chr(10)).run():
        if tok.kind != "NEWLINE" and tok.kind != "END":
            cursor.tokens.append(tok)
    p: MPat = mt_parse_pat(cursor)
    if mt_cur(cursor).kind != 'END':
        raise ValueError('trailing tokens in match pattern')
    return p

def mt_pat_names(p: MPat, out: list[str]) -> None:
    k: str = p.kind
    if k in ('capture', 'star', 'dstar'):
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
        return
    if k == 'as':
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
    if k == 'map':
        if len(p.name) > 0 and p.name != '_':
            out.append(p.name)
    i: int = 0
    while i < len(p.kids):
        mt_pat_names(p.kids[i], out)
        i += 1


# 先用推导式的临时作用域保存借用值；guard 读暂存槽。只有完整匹配后才提交。

def mt_scope_decl(m: IrMod, f: IrFn, env: Env, nm: str) -> None:
    if closure_index(nm, f.cells) >= 0 or closure_index(nm, f.captures) >= 0:
        unsup("match capture of closure variable: " + nm)
    if fn_slot_find(f, nm) < 0:
        if gfind(m, nm) < 0:
            sid: int = fn_slot_new(f, "unknown")
            f.slot_names[sid] = nm
            f.ann_unknown[sid] = 1
            env.set(nm, "unknown")
        elif f.idx != 0 and idx_in_list(nm, env.declared_globals) < 0:
            unsup("match capture shadows a module global: " + nm)
    comp_slot_bind(m, f, nm, "unknown")

def mt_subject_store(m: IrMod, f: IrFn, sid: int, v: int, vty: str, ty: str) -> None:
    # lower_match 的 new_temp_slot + store_slot：被匹配值存进临时槽后由
    # 槽持有一份引用（出口 release_heap_slots 释放，与调用方临时栈的各一份互不
    # 干扰）。unknown/联合域走注册表，堆域走类型化 inc，标量只存值。
    if ty_union_domain(ty) == 1 or ty == "unknown":
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        else:
            rc_inc_unknown(m, f, v)
        old: int = e_load_slot(m, f, sid, ty)
        e_store_slot(m, f, sid, v)
        rc_dec_unknown(m, f, old)
        f.ownership.mark_dynamic(sid)
        f.ownership.acquire(sid)
        return
    if is_heap(m.imports, ty) == True:
        if fresh_take(f, v) == 1:
            rc_temp_take(m, f, v)
            f.rc_pushes -= 1
        elif vty in ("unknown", ""):
            rc_inc_unknown(m, f, v)
        else:
            rc_inc(m, f, v)
        old2: int = e_load_slot(m, f, sid, ty)
        e_store_slot(m, f, sid, v)
        rc_dec(m, f, old2)
        f.ownership.acquire(sid)
        return
    e_store_slot(m, f, sid, v)

def mt_bind(m: IrMod, f: IrFn, env: Env, nm: str, v: int, vty: str, fail: int) -> None:
    if nm in ("", "_"):
        return
    k: int = comp_slot_lookup(m, nm)
    if k < 0:
        unsup("undeclared match capture: " + nm)
    frame: int = len(m.semantic.scopes) - 1
    sid: int = m.semantic.scopes[frame].slots[k]
    if idx_in_list(nm, f.match_bound) >= 0:
        ty: str = m.semantic.scopes[frame].types[k]
        old: int = e_load_slot(m, f, sid, ty)
        mt_test(m, f, mt_eq_pair(m, f, old, ty, v, vty), fail)
        return
    f.match_bound.append(nm)
    m.semantic.scopes[frame].types[k] = vty
    e_store_slot(m, f, sid, v)

def mt_expr_node(src: str) -> Node:
    # 字面量/值模式：把模式文本当表达式重新解析，复用既有表达式降级（常量池 /
    # big / 复数 / bytes / native 模块常量的成员读取都走同一条路径，不重复实现
    # 常量发射口径）。
    mod: Node = Node()
    try:
        mod = parse_source("_mtv = " + src + chr(10))
    except ValueError:
        unsup("match pattern literal/value: " + src)
    if len(mod.kids) != 1:
        unsup("match pattern literal/value: " + src)
    st: Node = mod.kids[0]
    if st.kind != "LABELED" or st.head != "Assign":
        unsup("match pattern literal/value: " + src)
    vals: list[Node] = maybe_grp(st, "value:")
    if len(vals) != 1:
        unsup("match pattern literal/value: " + src)
    return vals[0]

def mt_match_equal(m: IrMod, f: IrFn, env: Env, v: int, vty: str, p: MPat,
                   fail: int, optional: int) -> None:
    node: Node = mt_expr_node(p.lit)
    lt: str = expr_type(m, env, node)
    st: str = ty_opt_strip(vty)
    ltn: str = ty_opt_strip(lt)
    if ltn == IR_NONE:
        # None 是单例模式：主体静态类型是 Optional[T] 时 None 是真实可能值；
        # 非 Optional 的 int/str 等主体一律不匹配。Optional[int] 用 pa_dyn_none() 判空。
        if st != IR_NONE and st != "unknown" and st != "" and optional == 0:
            e_jump(m, f, fail)
            return
        if m.policy.dynamic_values and ty_opt_inner(vty) == IR_INT:
            mt_test(m, f, e_call_rt(m, f, "pa_any_is_none", IR_BOOL, [v]), fail)
            return
        z0: int = e_const_int(m, f, 0)
        mt_test(m, f, e_cmp(m, f, "eq", v, z0), fail)
        return
    if ltn == "complex":
        lv: int = gen_expr(m, f, env, node)
        if st in ("unknown", ""):
            mt_test(m, f, e_call_rt(m, f, "pa_complex_eq_unknown", IR_BOOL, [v, lv]), fail)
            return
        if st != "complex":
            e_jump(m, f, fail)
            return
        mt_test(m, f, e_call_rt(m, f, "pa_complex_eq", IR_BOOL, [v, lv]), fail)
        return
    if ltn == IR_BOOL:
        # True/False 是单例模式（CPython 用 is 比较）：只有主体静态类型本身是
        # bool 时才可能匹配；unknown 主体在 pa 里无法区分 1 与 True → 拒绝。
        if st in ("unknown", ""):
            unsup("bool singleton pattern on unknown subject")
        if st != IR_BOOL:
            e_jump(m, f, fail)
            return
        lv2: int = gen_expr(m, f, env, node)
        mt_test(m, f, e_cmp(m, f, "eq", v, lv2), fail)
        return
    if ltn == "big":
        lv3: int = gen_expr(m, f, env, node)
        bv: int = v
        if st == IR_INT or st == IR_BOOL:
            bv = coerce(m, f, v, st, "big")
        elif st not in ("big", "unknown", ""):
            e_jump(m, f, fail)
            return
        cv: int = e_call_rt(m, f, "pa_big_cmp", IR_INT, [bv, lv3])
        z2: int = e_const_int(m, f, 0)
        mt_test(m, f, e_cmp(m, f, "eq", cv, z2), fail)
        return
    ln: int = mt_is_num(ltn)
    sn: int = mt_is_num(st)
    if ln == 1 and sn == 0 and st != "unknown" and st != "":
        e_jump(m, f, fail)
        return
    if ltn == IR_STR:
        if st in ("unknown", ""):
            lv4: int = gen_expr(m, f, env, node)
            mt_test(m, f, e_call_rt(m, f, "pa_str_eq_unknown", IR_BOOL, [v, lv4]), fail)
            return
        if st != IR_STR:
            e_jump(m, f, fail)
            return
    lv5: int = gen_expr(m, f, env, node)
    if ln == 1 and sn == 1:
        cty: str = IR_INT
        if ltn == IR_FLOAT or st == IR_FLOAT:
            cty = IR_FLOAT
        a2: int = coerce(m, f, v, st, cty)
        b2: int = coerce(m, f, lv5, ltn, cty)
        mt_test(m, f, e_cmp(m, f, "eq", a2, b2), fail)
        return
    mt_test(m, f, e_cmp(m, f, "eq", v, lv5), fail)

def mt_cls_is_sub(scope_ctx: PyImportContext, sub: int, base: int) -> bool:
    if sub == base:
        return True
    mro: list[int] = scope_ctx.registry.items[sub].mro
    for item in mro:
        if item == base:
            return True
    ci: int = scope_ctx.registry.items[sub].base_cid
    guard: int = 0
    while ci >= 0 and guard < 64:
        if ci == base:
            return True
        ci = scope_ctx.registry.items[ci].base_cid
        guard += 1
    return False

def mt_ty_matches_kind(kind: int, st: str) -> bool:
    if kind == 1:
        return True
    if kind == 2:
        if st == IR_INT or st == IR_BOOL:
            return True
        return False
    if kind == 3:
        return st == IR_BOOL
    if kind == 4:
        return st == IR_FLOAT
    if kind == 5:
        return st == IR_STR
    if kind == 6:
        return ty_is_list_ty(st) == 1
    if kind == 7:
        if ty_is_dict_ty(st):
            return True
        return False
    if kind == 8:
        return ty_is_tuple_ty(st) == 1
    if kind == 9:
        if ty_is_set_ty(st):
            return True
        return False
    if kind == 10:
        return st == "complex"
    return False

def mt_pat_seq(m: IrMod, f: IrFn, env: Env, p: MPat, v: int, vty: str,
               fail: int, optional: int) -> None:
    st: str = ty_opt_strip(vty)
    if st == IR_STR:
        e_jump(m, f, fail)
        return
    isl: int = ty_is_list_ty(st)
    ist: int = ty_is_tuple_ty(st)
    if st == "unknown" or st == "":
        mt_test(m, f, e_call_rt(m, f, "pa_is_seq", IR_BOOL, [v]), fail)
        st = "unknown"
    elif isl == 0 and ist == 0:
        e_jump(m, f, fail)
        return
    nkid: int = len(p.kids)
    fixed: int = nkid
    if p.star >= 0:
        fixed = nkid - 1
    nlen: int = e_len(m, f, v)
    if p.star < 0:
        mt_test(m, f, e_cmp(m, f, "eq", nlen, e_const_int(m, f, fixed)), fail)
    else:
        c0: int = e_cmp(m, f, "lt", nlen, e_const_int(m, f, fixed))
        okb: int = fn_new_block(f, "pat.seq.ok")
        e_branch(m, f, c0, fail, okb)
        fn_switch(f, okb)
    elem: str = "unknown"
    if isl == 1:
        elem = m.semantic.types.list_element(st)
        if elem == "":
            elem = "unknown"
    ets: list[str] = []
    if ist == 1:
        ets = m.semantic.types.tuple_elements(st)
    tail_n: int = 0
    if p.star >= 0:
        tail_n = nkid - p.star - 1
    seen: int = 0
    i: int = 0
    while i < nkid:
        kid: MPat = p.kids[i]
        if i == p.star:
            if kid.kind == "star" and len(kid.name) > 0 and kid.name != "_":
                stop: int = nlen
                if tail_n > 0:
                    stop = e_bin(m, f, "sub", nlen, e_const_int(m, f, tail_n))
                rty: str = "list[" + elem + "]"
                st0: int = e_const_int(m, f, p.star)
                sp0: int = e_const_int(m, f, 1)
                rest: int = e_call_rt(m, f, "pa_list_slice", rty, [v, st0, stop, sp0])
                if is_heap(m.imports, rty) == True:
                    rc_temp_push(m, f, rest)
                mt_bind(m, f, env, kid.name, rest, rty, fail)
            i += 1
            continue
        if p.star >= 0 and i > p.star:
            from_end: int = tail_n - (i - p.star - 1)
            iv: int = e_bin(m, f, "sub", nlen, e_const_int(m, f, from_end))
            et: str = elem
            if ist == 1 and from_end > 0 and len(ets) >= from_end:
                et = ets[len(ets) - from_end]
            ev: int = e_index_get(m, f, v, iv, et)
            mt_pat_lower(m, f, env, kid, ev, et, fail, 0)
        else:
            iv2: int = e_const_int(m, f, seen)
            seen += 1
            et2: str = elem
            if ist == 1 and i < len(ets):
                et2 = ets[i]
            ev2: int = e_index_get(m, f, v, iv2, et2)
            mt_pat_lower(m, f, env, kid, ev2, et2, fail, 0)
        i += 1

def mt_pat_map(m: IrMod, f: IrFn, env: Env, p: MPat, v: int, vty: str,
               fail: int, optional: int) -> None:
    st: str = ty_opt_strip(vty)
    if st in ("unknown", ""):
        mt_test(m, f, e_call_rt(m, f, "pa_is_dict", IR_BOOL, [v]), fail)
    elif not ty_is_dict_ty(st):
        e_jump(m, f, fail)
        return
    kt: str = "unknown"
    vt: str = "unknown"
    if ty_is_dict_ty(st):
        inner: str = dict_inner_ty(st)
        if inner != "":
            parts: list[str] = ty_split_top(inner)
            if parts:
                kt = parts[0]
            if len(parts) > 1:
                vt = parts[1]
    keys: list[int] = []
    i: int = 0
    while i < len(p.keys):
        kn: Node = mt_expr_node(p.keys[i])
        kty: str = expr_type(m, env, kn)
        kv: int = gen_expr(m, f, env, kn)
        if kt != "unknown" and kt != "":
            kv = coerce(m, f, kv, kty, kt)
        keys.append(kv)
        i += 1
    if vt == "unknown" or kt == "unknown":
        # 未建模 dict 域（主体 unknown）——值用 pa_dict_get_or 在包含性测试
        # **之前**取（缺键给默认值、不抛 KeyError；取值/测试顺序无可观察差异），
        # 避免形成 O2 融合要的「contains → branch → get」形状（融合要求值域可
        # 建模，unknown 值域无法反推 try_get 值出口槽）。
        zd: int = e_const_int(m, f, 0)
        i = 0
        while i < len(keys):
            ev0: int = e_call_rt(m, f, "pa_dict_get_or", vt, [v, keys[i], zd])
            mt_test(m, f, e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [v, keys[i]]), fail)
            mt_pat_lower(m, f, env, p.kids[i], ev0, vt, fail, 0)
            i += 1
    else:
        # 两段式：先全部键的存在性检查，再逐个取值套子模式。这样 contains 与 get
        # 不相邻，不命中 -O2 的 dict contains+get 融合（融合出的 try_get 值出口槽在
        # 「值被直接消费而非 load.slot」的形状下无法反推），语义不变。
        i = 0
        while i < len(keys):
            mt_test(m, f, e_call_rt(m, f, "pa_dict_contains", IR_BOOL, [v, keys[i]]), fail)
            i += 1
        i = 0
        while i < len(keys):
            ev: int = e_call_rt(m, f, "pa_dict_get", vt, [v, keys[i]])
            mt_pat_lower(m, f, env, p.kids[i], ev, vt, fail, 0)
            i += 1
    if len(p.name) > 0 and p.name != "_":
        dty: str = "dict[" + kt + ", " + vt + "]"
        cp: int = e_call_rt(m, f, "pa_dict_copy", dty, [v])
        if is_heap(m.imports, dty) == True:
            rc_temp_push(m, f, cp)
        j: int = 0
        while j < len(keys):
            one: int = e_const_int(m, f, 1)
            e_call_rt_void(m, f, "pa_dict_remove", [cp, keys[j], one])
            j += 1
        mt_bind(m, f, env, p.name, cp, dty, fail)

def mt_pat_lower(m: IrMod, f: IrFn, env: Env, p: MPat, v: int, vty: str,
                 fail: int, optional: int) -> None:
    k: str = p.kind
    if k == "wild":
        return
    if k == "capture":
        mt_bind(m, f, env, p.name, v, ty_opt_strip(vty), fail)
        return
    if k == "as":
        mt_pat_lower(m, f, env, p.kids[0], v, vty, fail, optional)
        mt_bind(m, f, env, p.name, v, ty_opt_strip(vty), fail)
        return
    if k in ("lit", "value"):
        mt_match_equal(m, f, env, v, vty, p, fail, optional)
        return
    if k == "or":
        names: list[str] = []
        mt_pat_names(p, names)
        if names:
            # OR 模式的分支捕获（CPython：每个分支必须绑定同名变量）。各分支
            # 捕获值的静态类型可能不同 → 捕获槽统一落 unknown 域（动态域），匹配
            # 成功后按普通赋值写回变量（= 各分支类型的 join；不收窄到某一分支）。
            frame: int = len(m.semantic.scopes) - 1
            jn: int = 0
            while jn < len(names):
                kn: int = comp_slot_lookup(m, names[jn])
                if kn >= 0:
                    m.semantic.scopes[frame].types[kn] = "unknown"
                jn += 1
        done: int = fn_new_block(f, "pat.or.ok")
        last: int = len(p.kids) - 1
        j = 0
        while j < len(p.kids):
            bmark: int = len(f.match_bound)
            nf: int = fn_new_block(f, "pat.or.next")
            tgt: int = nf
            if j == last:
                tgt = fail
            mt_pat_lower(m, f, env, p.kids[j], v, vty, tgt, optional)
            e_jump(m, f, done)
            fn_switch(f, nf)
            while len(f.match_bound) > bmark:
                f.match_bound.pop()
            j += 1
        if names:
            # 各分支的 mt_bind 会把槽类型改回分支自身类型；出口统一回 unknown，
            # 写回变量时按动态域处理（与上面预置的类型口径一致）。
            frame2: int = len(m.semantic.scopes) - 1
            jn2: int = 0
            while jn2 < len(names):
                kn2: int = comp_slot_lookup(m, names[jn2])
                if kn2 >= 0:
                    m.semantic.scopes[frame2].types[kn2] = "unknown"
                jn2 += 1
        fn_switch(f, done)
        return
    if k == "seq":
        mt_pat_seq(m, f, env, p, v, vty, fail, optional)
        return
    if k == "map":
        mt_pat_map(m, f, env, p, v, vty, fail, optional)
        return
    if k == "class":
        mt_pat_class(m, f, env, p, v, vty, fail, optional)
        return
    unsup("match pattern kind " + k)

def mt_gen_match(m: IrMod, f: IrFn, env: Env, n: Node) -> None:
    if len(n.kids) < 1:
        unsup("match without subject")
    subj: Node = n.kids[0]
    sty: str = expr_type(m, env, subj)
    sv: int = gen_expr(m, f, env, subj)
    sslot: int = fn_slot_new(f, sty)
    mt_subject_store(m, f, sslot, sv, sty, sty)
    end: int = fn_new_block(f, "match.end")
    gpos: int = 1
    i: int = 0
    while i < len(n.groups):
        guard: Node = Node()
        glab: str = "no"
        if i < len(n.labels):
            glab = n.labels[i]
        if glab == "yes":
            if gpos >= len(n.kids):
                unsup("match guard expression missing")
            guard = n.kids[gpos]
            gpos += 1
        fail: int = fn_new_block(f, "match.fail")
        p: MPat = MPat()
        try:
            p = mt_parse_pattern(n.patterns[i])
        except ValueError:
            unsup("match pattern: " + n.patterns[i])
        comp_scope_push(m)
        depth: int = len(m.semantic.scopes) - 1
        bmark: int = len(f.match_bound)
        names: list[str] = []
        mt_pat_names(p, names)
        j: int = 0
        while j < len(names):
            if comp_slot_lookup(m, names[j]) < 0:
                mt_scope_decl(m, f, env, names[j])
            j += 1
        mt_pat_lower(m, f, env, p, sv, sty, fail, mt_is_opt(sty))
        if guard.kind != "":
            gv: int = gen_expr(m, f, env, guard)
            gty: str = expr_type(m, env, guard)
            gb: int = truth_val(m, f, env, gv, gty)
            gok: int = fn_new_block(f, "match.guard")
            e_branch(m, f, gb, gok, fail)
            fn_switch(f, gok)
        # 保存这一层的槽表，退出临时作用域后按普通赋值写回，覆盖旧值也会释放。
        dest: list[str] = m.semantic.scopes[depth].names
        slots: list[int] = m.semantic.scopes[depth].slots
        types: list[str] = m.semantic.scopes[depth].types
        comp_scope_pop(m)
        j = 0
        while j < len(dest):
            tg: Node = new_node("LEAF", "Name(" + dest[j] + ")")
            gen_assign_to(m, f, env, tg, e_load_slot(m, f, slots[j], types[j]), types[j])
            j += 1
        while len(f.match_bound) > bmark:
            f.match_bound.pop()
        gen_stmts(m, f, env, n.groups[i].kids)
        if not fn_term(f):
            e_jump(m, f, end)
        fn_switch(f, fail)
        i += 1
    e_jump(m, f, end)
    fn_switch(f, end)

def match_args_lit(n: Node) -> list[str]:
    # __match_args__ 的字符串常量元组字面量 → 字段名表。只认
    #「Tuple + 全字符串常量」形态；其它形态返回空表（调用方 fail-closed，
    # 不按字段声明序猜，避免顺序/子集不同时位置模式静默错位）。
    out: list[str] = []
    if n.kind != "SEQ" or n.head != "Tuple":
        return out
    i: int = 0
    while i < len(n.kids):
        k: Node = n.kids[i]
        if cls_lit_ty(k) != IR_STR:
            return out
        inner: str = const_inner(k.head)
        if len(inner) < 2:
            return out
        q: str = inner[0]
        if inner[len(inner) - 1] != q:
            return out
        out.append(decode_str_inner(inner[1:len(inner) - 1]))
        i += 1
    return out

def mt_is_opt(ty: str) -> int:
    if len(ty) > 7 and ty.endswith(" | None"):
        return 1
    return 0

def mt_is_num(ty: str) -> int:
    if ty == IR_INT or ty == IR_BOOL or ty == IR_FLOAT:
        return 1
    return 0

def mt_pat_class(m: IrMod, f: IrFn, env: Env, p: MPat, v: int, vty: str,
                 fail: int, optional: int) -> None:
    nm: str = p.name
    if nm.find(".") >= 0:
        kd: int = nm.rfind(".")
        amod: str = pymod_alias_find(m.imports, nm[0:kd])
        if amod == "":
            amod = nm[0:kd]
        mpci: int = pymodcls_of_attr(m.imports, amod, nm[kd + 1:])
        if mpci < 0:
            unsup("qualified class pattern: " + nm)
        if m.imports.layouts[mpci].is_exc == 1:
            if p.npos > 0 or len(p.keys) > 0:
                unsup("exception class pattern with sub-patterns: " + nm)
            cs0: int = e_const_str(m, f, intern_str(m, m.imports.layouts[mpci].key))
            mt_test(m, f, e_call_rt(m, f, "pa_is_exc", IR_BOOL, [v, cs0]), fail)
            return
        qm: int = e_const_str(m, f, intern_str(m, m.imports.layouts[mpci].key))
        mt_test(m, f, e_call_rt(m, f, "pa_is_named_class", IR_BOOL, [v, qm]), fail)
        if p.npos > 0:
            ma2: list[str] = m.imports.layouts[mpci].match_args
            if len(ma2) < p.npos:
                unsup("positional class pattern needs __match_args__: " + nm)
            jpm: int = 0
            while jpm < p.npos:
                fpn: str = ma2[jpm]
                fpoff: int = pymodcls_field_off(m.imports, mpci, fpn)
                if fpoff < 0:
                    unsup("class pattern field: " + nm + "." + fpn)
                fpty2: str = pymodcls_field_ty(m.imports, mpci, fpn)
                if fpty2 == "":
                    fpty2 = "unknown"
                fpv2: int = e_field_get(m, f, v, fpoff, fpty2)
                mt_pat_lower(m, f, env, p.kids[jpm], fpv2, fpty2, fail, 0)
                jpm += 1
        jm: int = 0
        while jm < len(p.keys):
            fkn: str = p.keys[jm]
            fkoff: int = pymodcls_field_off(m.imports, mpci, fkn)
            if fkoff < 0:
                unsup("class pattern field: " + nm + "." + fkn)
            fkty: str = pymodcls_field_ty(m.imports, mpci, fkn)
            if fkty == "":
                fkty = "unknown"
            fkv: int = e_field_get(m, f, v, fkoff, fkty)
            mt_pat_lower(m, f, env, p.kids[p.npos + jm], fkv, fkty, fail, 0)
            jm += 1
        return
    st: str = ty_opt_strip(vty)
    ci: int = cls_find(m.imports, nm)
    if ci >= 0:
        if m.imports.registry.items[ci].is_exc == 1:
            if p.npos > 0 or len(p.keys) > 0:
                unsup("exception class pattern with sub-patterns: " + nm)
            cs: int = e_const_str(m, f, intern_str(m, m.imports.registry.items[ci].name))
            mt_test(m, f, e_call_rt(m, f, "pa_is_exc", IR_BOOL, [v, cs]), fail)
            return
        need: int = 1
        sci: int = cls_find(m.imports, st)
        if st in ("unknown", ""):
            need = 1
        elif sci >= 0:
            if mt_cls_is_sub(m.imports, sci, ci):
                # 主体静态类型是模式类的子类：必然匹配；Optional 还要排 None。
                need = optional
            elif mt_cls_is_sub(m.imports, ci, sci):
                # 模式类是主体静态类型的子类：运行期才知道是不是子类实例（否则
                # 会把基类实例按子类字段布局读越界）。
                need = 1
            else:
                e_jump(m, f, fail)
                return
        else:
            # 主体是标量/容器：类模式必然不匹配（也避免把标量当对象指针读）。
            e_jump(m, f, fail)
            return
        if optional == 1:
            z1: int = e_const_int(m, f, 0)
            mt_test(m, f, e_cmp(m, f, "ne", v, z1), fail)
        if need == 1:
            q: int = e_const_str(m, f, intern_str(m, m.imports.registry.items[ci].qual))
            mt_test(m, f, e_call_rt(m, f, "pa_is_named_class", IR_BOOL, [v, q]), fail)
        if p.npos > 0:
            # 位置类模式按类体 __match_args__ 的字面量字段名表绑定
            # （CPython 语义；未声明/非字面量/继承来的表都不猜 → fail-closed）。
            ma: list[str] = m.imports.registry.items[ci].match_args
            if len(ma) < p.npos:
                unsup("positional class pattern needs __match_args__: " + nm)
            jp: int = 0
            while jp < p.npos:
                fpname: str = ma[jp]
                fpi: int = cls_field_find(m.imports.registry.items[ci], fpname)
                if fpi < 0:
                    unsup("class pattern field: " + nm + "." + fpname)
                fpty: str = m.imports.registry.items[ci].field_tys[fpi]
                fpv: int = e_field_get(m, f, v, 8 * (1 + fpi), fpty)
                mt_pat_lower(m, f, env, p.kids[jp], fpv, fpty, fail, 0)
                jp += 1
        j: int = 0
        while j < len(p.keys):
            fi: int = cls_field_find(m.imports.registry.items[ci], p.keys[j])
            if fi < 0:
                unsup("class pattern field: " + nm + "." + p.keys[j])
            fty: str = m.imports.registry.items[ci].field_tys[fi]
            fv: int = e_field_get(m, f, v, 8 * (1 + fi), fty)
            mt_pat_lower(m, f, env, p.kids[p.npos + j], fv, fty, fail, 0)
            j += 1
        return
    if is_exc_name(nm):
        if p.npos > 0 or len(p.keys) > 0:
            unsup("exception class pattern with sub-patterns: " + nm)
        cs2: int = e_const_str(m, f, intern_str(m, nm))
        mt_test(m, f, e_call_rt(m, f, "pa_is_exc", IR_BOOL, [v, cs2]), fail)
        return
    kind: int = mt_builtin_pat_kind(nm)
    if kind == 0:
        unsup("unknown class in class pattern: " + nm)
    if st in ("unknown", ""):
        if p.npos > 0 or len(p.keys) > 0:
            unsup("builtin class pattern with sub-patterns: " + nm)
        if kind == 1:
            return
        if kind == 5:
            mt_test(m, f, e_call_rt(m, f, "pa_is_str", IR_BOOL, [v]), fail)
            return
        if kind == 10:
            mt_test(m, f, e_call_rt(m, f, "pa_is_complex", IR_BOOL, [v]), fail)
            return
        # 原始 int/float 没有运行期标签，无法对 unknown 主体判类型（同）。
        unsup("builtin type pattern on unknown subject: " + nm)
    if not mt_ty_matches_kind(kind, st):
        e_jump(m, f, fail)
    return

def mt_builtin_pat_kind(nm: str) -> int:
    if nm == "object":
        return 1
    if nm == "int":
        return 2
    if nm == "bool":
        return 3
    if nm == "float":
        return 4
    if nm == "str":
        return 5
    if nm == "list":
        return 6
    if nm == "dict":
        return 7
    if nm == "tuple":
        return 8
    if nm == "set":
        return 9
    if nm == "complex":
        return 10
    return 0

def mt_eq_pair(m: IrMod, f: IrFn, a: int, aty: str, b: int, bty: str) -> int:
    if mt_is_num(aty) == 1 and mt_is_num(bty) == 1:
        cty: str = IR_INT
        if aty == IR_FLOAT or bty == IR_FLOAT:
            cty = IR_FLOAT
        a2: int = coerce(m, f, a, aty, cty)
        b2: int = coerce(m, f, b, bty, cty)
        return e_cmp(m, f, "eq", a2, b2)
    return e_cmp(m, f, "eq", a, b)

def mt_test(m: IrMod, f: IrFn, cond: int, fail: int) -> None:
    ok: int = fn_new_block(f, "pat.ok")
    e_branch(m, f, cond, ok, fail)
    fn_switch(f, ok)
