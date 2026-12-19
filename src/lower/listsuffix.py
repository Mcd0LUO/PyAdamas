# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_listsuffix.py —— M2：stage0 cpp-final:src/lower/list_suffix.cpp（B2 唯一持有者
# list 后缀原地收缩）的移植（自 lower_borrow.py 之后新增的 lower 组尾段）。
# 顺序契约：lower_borrow.py → lower_listsuffix.py → lower_io.py（被 lower_mod2 的
# -O2 finalize 段调用，位置 = stage0 finalize_borrow_slots：str_iadd_refine 之后、
# borrow_readonly_slots 之前；运行期解析函数名即可，无模块级依赖）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# lower_listsuffix.py — M2：stage0 cpp-final:src/lower/list_suffix.cpp 的 -O2 后置精化移植
#
# 目标形态（stage0 -O2 默认开；匹配 lower_copy_range_idiom 的两条边）：
#   %m = list.new{}                 ; rest = []（若带 rc_temp/rc_temp_take 对也认）
#   %old = load.slot d; store.slot d, %m; rc_dec(%old)
#   ... lo/hi/dst/src/heap 五个直接读取 ...
#   copy_range(dst, src, lo, hi, heap)
#   cmp.lt lo, hi; branch -> kfinal / end
#   kfinal: const 1; bin.sub hi,1; store.slot k; jump end
#   end:   load d; rc_inc; load s; store s; rc_dec; jump next（即 `src = rest`）
# 改写：块 b 截断到 copy_range 之前，删 prologue，追加
#   %rv = list.self_suffix(src, lo, hi); jump next
# 原 kfinal / end 块保留（不可达，后续 prune 清理）。
#
# 安全条件全部照抄 stage0（fail-closed）：只匹配两条边的精确菱形；k 不可观察；
# 两个列表均无别名、非形参、owned 非 unknown；能证明 lo>=0、hi<=len(src)；
# 不能证明时连同 prologue 一起保留。语义等价性由 stage0 difftest 兜底（本移植
# 只在 -O2 lowering 后置位置生效；canonical(-O0)/本语料零调用，产物逐字节不变）。


NO_CONST: int = -1000000


def ls_slot(r: Rec) -> int:
    # 槽类指令的槽号（load.slot/store.slot/slot.addr）；其余指令 -1。
    op: str = r.op
    if op == "load.slot":
        return rec_text_slot(r.text, "load.slot s")
    if op == "store.slot":
        return rec_text_slot(r.text, "store.slot s")
    if op == "slot.addr":
        return rec_text_slot(r.text, "slot.addr s")
    return -1


def ls_operand(r: Rec, i: int) -> int:
    # 第 i 个操作数 vreg（不含 dst）；越界 -1。
    ops: list[int] = borrow_operands(r)
    if i >= 0 and i < len(ops):
        return ops[i]
    return -1


def ls_loads(r: Rec, slot: int) -> bool:
    if r.op != "load.slot" or r.dst < 0:
        return False
    return ls_slot(r) == slot


def ls_unary_rt(r: Rec, name: str, v: int) -> bool:
    # call.rt name 恰一个实参 v。
    if r.op != "call.rt":
        return False
    if borrow_rt_name(r.text) != name:
        return False
    a: list[int] = borrow_call_vregs(r.text)
    if len(a) != 1 or a[0] != v:
        return False
    return True


def ls_bb_first(r: Rec) -> int:
    tg: list[int] = borrow_bb_targets(r)
    if len(tg) >= 1:
        return tg[0]
    return -1


def ls_bb_second(r: Rec) -> int:
    tg: list[int] = borrow_bb_targets(r)
    if len(tg) >= 2:
        return tg[1]
    return -1


def ls_def_const(f: IrFn, v: int) -> int:
    # def_of 的第一条定义：是 const.int 就返回其值，否则 NO_CONST。
    if v < 0:
        return NO_CONST
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[Rec] = f.blocks[bi].insts
        j: int = 0
        while j < len(ins):
            if ins[j].dst == v:
                if ins[j].op == "const.int":
                    return borrow_const_int(ins[j].text)
                return NO_CONST
            j += 1
        bi += 1
    return NO_CONST


def ls_list_kind(ty: str) -> int:
    # stage0 list_kind 的 List 分支（IR 文本口径）：未知/缺元素面 -> 3（必然
    # 不匹配 copy_range 的 0/1/4 heap 实参，与 stage0 MakeList.imm 比较同向）。
    if ty == "list":
        return 3
    et: str = container_elem_ty(ty)
    if et == "":
        return 3
    if et == IR_FLOAT:
        return 4
    if is_heap(et) == True:
        return 1
    return 0


def ls_local_list(f: IrFn, slot: int) -> bool:
    # stage0 local_list：列表槽、非形参、owned、非 unknown。
    if slot < 0 or slot >= len(f.slot_ty):
        return False
    if ty_is_list_ty(f.slot_ty[slot]) != 1:
        return False
    p: int = 0
    while p < len(f.params):
        if f.params[p] == slot:
            return False
        p += 1
    # stage0 IRFunction::new_slot：slot_owned 初值 = ir_is_heap(ty)（已知堆槽默认
    # owned）；unknown 槽由 store 期置位（selfhost 的 slot_owned 只记这一部分）。
    owned: bool = False
    if is_heap(f.slot_ty[slot]) == True:
        owned = True
    if slot < len(f.slot_owned) and f.slot_owned[slot] == 1:
        owned = True
    k: int = 0
    while k < len(f.owned_false):
        if f.owned_false[k] == slot:
            owned = False
        k += 1
    if not owned:
        return False
    if slot < len(f.slot_unknown) and f.slot_unknown[slot] != 0:
        return False
    return True


class LsProof:
    # 一次构建的 use/pred 快照（stage0 SuffixProof 同口径；按操作数计数，
    # 只记最后一条消费指令的块/位置）。
    f: IrFn
    nv: int
    use_count: list[int]
    use_b: list[int]
    use_p: list[int]
    pred: list[list[int]]

    def __init__(self, f: IrFn) -> None:
        self.f = f
        self.nv = f.nv
        self.use_count = borrow_zero_list(f.nv)
        self.use_b = borrow_minus_list(f.nv)
        self.use_p = borrow_minus_list(f.nv)
        self.pred = []
        nb: int = len(f.blocks)
        b: int = 0
        while b < nb:
            e: list[int] = []
            self.pred.append(e)
            b += 1
        b = 0
        while b < nb:
            ins: list[Rec] = f.blocks[b].insts
            j: int = 0
            while j < len(ins):
                r: Rec = ins[j]
                ops: list[int] = borrow_operands(r)
                k: int = 0
                while k < len(ops):
                    u: int = ops[k]
                    if u >= 0 and u < self.nv:
                        self.use_count[u] += 1
                        self.use_b[u] = b
                        self.use_p[u] = j
                    k += 1
                if r.op == "branch":
                    tg: list[int] = borrow_bb_targets(r)
                    k = 0
                    while k < len(tg):
                        t: int = tg[k]
                        if t >= 0 and t < nb:
                            self.pred[t].append(b)
                        k += 1
                elif r.op == "jump":
                    tg2: list[int] = borrow_bb_targets(r)
                    if len(tg2) >= 1 and tg2[0] >= 0 and tg2[0] < nb:
                        self.pred[tg2[0]].append(b)
                j += 1
            b += 1


def ls_fresh(pr: LsProof, v: list[Rec], st: int, heap: int, empty: int) -> int:
    # stage0 SuffixProof::fresh：st 是 store.slot d, %m；返回 MakeList 位置，
    # 失败 -1。empty=1 时要求空表字面量。
    if st < 2 or st + 1 >= len(v):
        return -1
    old: Rec = v[st - 1]
    dslot: int = ls_slot(v[st])
    if dslot < 0:
        return -1
    if not ls_loads(old, dslot):
        return -1
    if old.dst < 0 or old.dst >= pr.nv:
        return -1
    if pr.use_count[old.dst] != 1:
        return -1
    if not ls_unary_rt(v[st + 1], "pa_rc_dec", old.dst):
        return -1
    m: int = borrow_comma_vreg(v[st].text)
    mk: int = st - 2
    if mk >= 2 and ls_unary_rt(v[mk], "pa_rc_temp_take", m) and ls_unary_rt(v[mk - 1], "pa_rc_temp", m):
        mk -= 2
    mkrec: Rec = v[mk]
    # 注意：空表字面量的 Rec.op 是 "list.new{}"（fn_def 按首个空格切 op），
    # 非空是 "list.new{%a,"；统一按文本前缀判 MakeList。
    if mkrec.text.find("list.new{") < 0 or mkrec.dst != m:
        return -1
    if ls_list_kind(mkrec.typ) != heap:
        return -1
    if empty == 1 and len(borrow_operands(mkrec)) != 0:
        return -1
    if m < 0 or m >= pr.nv:
        return -1
    if pr.use_count[m] != st - mk - 1:
        return -1
    return mk


def ls_diamond(pr: LsProof, b: int, i: int, d: int, s: int, out: list[int]) -> bool:
    # 只跳过精确的 kfinal -> end / end 菱形（stage0 SuffixProof::diamond）。
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if i + 3 != len(v):
        return False
    cmp_i: Rec = v[i + 1]
    br: Rec = v[i + 2]
    cargs: list[int] = borrow_call_vregs(v[i].text)
    if cmp_i.op != "cmp.lt":
        return False
    cops: list[int] = borrow_operands(cmp_i)
    if len(cops) != 2 or cops[0] != cargs[2] or cops[1] != cargs[3]:
        return False
    if br.op != "branch":
        return False
    bops: list[int] = borrow_operands(br)
    if len(bops) != 1 or bops[0] != cmp_i.dst:
        return False
    if cmp_i.dst < 0 or cmp_i.dst >= pr.nv or pr.use_count[cmp_i.dst] != 1:
        return False
    setb: int = ls_bb_first(br)
    endb: int = ls_bb_second(br)
    if setb <= 0 or endb <= 0 or setb == endb:
        return False
    if setb >= len(f.blocks) or endb >= len(f.blocks):
        return False
    if len(pr.pred[setb]) != 1 or len(pr.pred[endb]) != 2:
        return False
    a: list[Rec] = f.blocks[setb].insts
    if len(a) != 4:
        return False
    if a[0].op != "const.int" or borrow_const_int(a[0].text) != 1:
        return False
    if a[1].op != "bin.sub":
        return False
    aops: list[int] = borrow_operands(a[1])
    if len(aops) != 2 or aops[0] != cargs[3] or aops[1] != a[0].dst:
        return False
    if a[2].op != "store.slot" or borrow_comma_vreg(a[2].text) != a[1].dst:
        return False
    if a[3].op != "jump" or ls_bb_first(a[3]) != endb:
        return False
    if a[0].dst < 0 or pr.use_count[a[0].dst] != 1:
        return False
    if a[1].dst < 0 or pr.use_count[a[1].dst] != 1:
        return False
    k: int = ls_slot(a[2])
    if k < 0 or k >= len(f.slot_ty):
        return False
    if f.slot_ty[k] != IR_INT:
        return False
    t: list[Rec] = f.blocks[endb].insts
    if len(t) != 6:
        return False
    if not ls_loads(t[0], d):
        return False
    if t[0].dst < 0 or t[0].dst >= pr.nv or pr.use_count[t[0].dst] != 2:
        return False
    if not ls_unary_rt(t[1], "pa_rc_inc", t[0].dst):
        return False
    if not ls_loads(t[2], s):
        return False
    if t[2].dst < 0 or t[2].dst >= pr.nv or pr.use_count[t[2].dst] != 1:
        return False
    if t[3].op != "store.slot" or ls_slot(t[3]) != s or borrow_comma_vreg(t[3].text) != t[0].dst:
        return False
    if not ls_unary_rt(t[4], "pa_rc_dec", t[2].dst):
        return False
    if t[5].op != "jump":
        return False
    out[0] = endb
    out[1] = k
    return True


def ls_lower_bound(pr: LsProof, b: int, lo_pos: int) -> bool:
    # lo 是非负常量，或唯一前驱刚验证过 head > 0（stage0 lower_bound）。
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    lo: Rec = v[lo_pos]
    if lo.op == "const.int":
        return borrow_const_int(lo.text) >= 0
    if b <= 0 or lo.op != "load.slot":
        return False
    if len(pr.pred[b]) != 1:
        return False
    pb: int = pr.pred[b][0]
    if pb < 0 or pb >= len(f.blocks):
        return False
    p: list[Rec] = f.blocks[pb].insts
    if len(p) < 4:
        return False
    n: int = len(p)
    x: Rec = p[n - 4]
    zero: Rec = p[n - 3]
    cmpr: Rec = p[n - 2]
    br: Rec = p[n - 1]
    if not ls_loads(x, ls_slot(lo)):
        return False
    if x.typ != IR_INT:
        return False
    if zero.op != "const.int" or borrow_const_int(zero.text) != 0:
        return False
    if cmpr.op != "cmp.gt" and cmpr.op != "cmp.ge":
        return False
    cops: list[int] = borrow_operands(cmpr)
    if len(cops) != 2 or cops[0] != x.dst or cops[1] != zero.dst:
        return False
    if br.op != "branch" or ls_bb_first(br) != b:
        return False
    bops: list[int] = borrow_operands(br)
    if len(bops) != 1 or bops[0] != cmpr.dst:
        return False
    slot: int = ls_slot(lo)
    j: int = 0
    while j < lo_pos:
        q: Rec = v[j]
        if q.op == "store.slot" and ls_slot(q) == slot:
            return False
        j += 1
    return True


def ls_upper_bound(pr: LsProof, b: int, pos: int, s: int) -> bool:
    # 对每条入边反向找 n = len(src)；中间只允许追加，碰到 src 重绑定即拒绝。
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if pos < 0 or pos >= len(v):
        return False
    hi: Rec = v[pos]
    if hi.op != "load.slot":
        return False
    hslot: int = ls_slot(hi)
    if hslot < 0:
        return False
    nb: int = len(f.blocks)
    work: list[int] = [b]
    seen: list[int] = borrow_zero_list(nb)
    while work:
        cur: int = work.pop()
        if cur < 0 or cur >= nb:
            return False
        if seen[cur] != 0:
            continue
        seen[cur] = 1
        vv: list[Rec] = f.blocks[cur].insts
        start: int = len(vv)
        if cur == b:
            start = pos
        found: bool = False
        j: int = start - 1
        while j >= 0:
            r: Rec = vv[j]
            if r.op == "store.slot":
                if ls_slot(r) == s:
                    return False
                if ls_slot(r) == hslot:
                    if j < 2:
                        return False
                    if not ls_loads(vv[j - 2], s):
                        return False
                    if vv[j - 1].op != "len":
                        return False
                    lops: list[int] = borrow_operands(vv[j - 1])
                    if len(lops) != 1 or lops[0] != vv[j - 2].dst:
                        return False
                    if borrow_comma_vreg(vv[j].text) != vv[j - 1].dst:
                        return False
                    found = True
                    break
            j -= 1
        if found:
            continue
        if cur == 0:
            return False
        if len(pr.pred[cur]) == 0:
            return False
        k: int = 0
        while k < len(pr.pred[cur]):
            work.append(pr.pred[cur][k])
            k += 1
    return True


def ls_safe(pr: LsProof, b: int, i: int, out: list[int]) -> bool:
    # stage0 SuffixProof::safe；成功时 out=[mk, next]。
    f: IrFn = pr.f
    v: list[Rec] = f.blocks[b].insts
    if i < 7 or i >= len(v):
        return False
    cargs: list[int] = borrow_call_vregs(v[i].text)
    if len(cargs) != 5:
        return False
    lo: Rec = v[i - 5]
    hi: Rec = v[i - 4]
    dst: Rec = v[i - 3]
    src: Rec = v[i - 2]
    heapr: Rec = v[i - 1]
    if lo.dst != cargs[2] or hi.dst != cargs[3] or dst.dst != cargs[0] or src.dst != cargs[1] or heapr.dst != cargs[4]:
        return False
    if dst.op != "load.slot" or src.op != "load.slot":
        return False
    if heapr.op != "const.int":
        return False
    heap: int = borrow_const_int(heapr.text)
    if heap != 0 and heap != 1 and heap != 4:
        return False
    d: int = ls_slot(dst)
    s: int = ls_slot(src)
    if d < 0 or s < 0:
        return False
    if s == d:
        return False
    if not ls_local_list(f, s) or not ls_local_list(f, d):
        return False
    if src.typ != dst.typ:
        return False
    st: int = i - 7
    if v[st].op != "store.slot" or ls_slot(v[st]) != d:
        return False
    mk: int = ls_fresh(pr, v, st, heap, 1)
    if mk < 0:
        return False
    dout: list[int] = [-1, -1]
    if not ls_diamond(pr, b, i, d, s, dout):
        return False
    endb: int = dout[0]
    kslot: int = dout[1]
    if not ls_lower_bound(pr, b, i - 5):
        return False
    if not ls_upper_bound(pr, b, i - 4, s):
        return False
    t: list[Rec] = f.blocks[endb].insts
    nxt: int = ls_bb_first(t[len(t) - 1])
    if nxt < 0 or nxt >= len(f.blocks):
        return False
    hislot: int = ls_slot(hi)
    loslot: int = ls_slot(lo)
    # src 只能由入口的新表和上面的赋值写入；dst 除本次分配、复制、赋值与
    # 出口清理外不能读写（不能证明时 prologue 也保留）。
    initialized: bool = False
    nb: int = len(f.blocks)
    bb: int = 0
    while bb < nb:
        if bb == endb:
            bb += 1
            continue
        ins: list[Rec] = f.blocks[bb].insts
        j: int = 0
        while j < len(ins):
            q: Rec = ins[j]
            qslot: int = ls_slot(q)
            if q.op == "slot.addr":
                if qslot == s or qslot == d or qslot == kslot or qslot == hislot:
                    return False
                if lo.op == "load.slot" and qslot == loslot:
                    return False
            if q.op == "load.slot" and qslot == kslot:
                return False
            if qslot != s and qslot != d:
                j += 1
                continue
            if q.op == "store.slot":
                if bb == b and j == st:
                    j += 1
                    continue
                qa: int = borrow_comma_vreg(q.text)
                zc: int = ls_def_const(f, qa)
                is_ret: bool = False
                if len(ins) > 0 and ins[len(ins) - 1].op == "return":
                    is_ret = True
                if is_ret and zc == 0:
                    j += 1
                    continue
                if qslot != s or bb != 0 or initialized:
                    return False
                init_mk: int = ls_fresh(pr, ins, j, heap, 0)
                if init_mk < 0:
                    return False
                initialized = True
                j += 1
                continue
            if q.op != "load.slot":
                j += 1
                continue
            if q.dst < 0 or q.dst >= pr.nv:
                return False
            if pr.use_count[q.dst] != 1 or pr.use_b[q.dst] != bb:
                return False
            ub: int = pr.use_b[q.dst]
            up: int = pr.use_p[q.dst]
            if ub < 0 or up < 0 or ub >= nb:
                return False
            uins: list[Rec] = f.blocks[ub].insts
            if up >= len(uins):
                return False
            u: Rec = uins[up]
            if ls_unary_rt(u, "pa_rc_dec", q.dst):
                j += 1
                continue
            if bb == b and (j == i - 3 or j == i - 2):
                j += 1
                continue
            if qslot != s:
                return False
            if (u.op == "len" or u.op == "index.get" or u.op == "index.get.unchecked") and ls_operand(u, 0) == q.dst:
                j += 1
                continue
            if u.op == "call.rt" and borrow_rt_name(u.text) == "pa_list_append":
                ua: list[int] = borrow_call_vregs(u.text)
                if len(ua) == 3 and ua[0] == q.dst:
                    kc: int = ls_def_const(f, ua[2])
                    if kc == heap:
                        j += 1
                        continue
            return False
        bb += 1
    if not initialized:
        return False
    out[0] = mk
    out[1] = nxt
    return True


def lower_list_suffix_on() -> bool:
    # stage0 main.cpp：PYADAMAS_LIST_SUFFIX 三态（未设 = opt_level>=2；设了
    # 非 "0" 非空 = 开；"0" = 关）。
    v = os.getenv("PYADAMAS_LIST_SUFFIX")
    if v == None:
        return lower_opt_level() >= 2
    s: str = v
    if s != "0" and len(s) > 0:
        return True
    return False


def list_suffix_refine_fn(f: IrFn) -> None:
    # stage0 list_suffix_refine：只在无老 handler / 无零开销 EH 区间 /
    # 非生成器（协程）的函数上证明区间。
    if f.has_handlers != 0 or f.is_coro != 0:
        return
    has_eh: bool = False
    b0: int = 0
    while b0 < len(f.blocks):
        ins0: list[Rec] = f.blocks[b0].insts
        for item in ins0:
            if item.op == "eh.begin":
                has_eh = True
        b0 += 1
    if has_eh:
        return
    pr: LsProof = LsProof(f)
    b: int = 0
    while b < len(f.blocks):
        v: list[Rec] = f.blocks[b].insts
        i: int = 0
        while i < len(v):
            r: Rec = v[i]
            if r.op != "call.rt" or borrow_rt_name(r.text) != "pa_list_copy_range":
                i += 1
                continue
            out: list[int] = [-1, -1]
            if not ls_safe(pr, b, i, out):
                i += 1
                continue
            mk: int = out[0]
            nxt: int = out[1]
            if mk < 0 or nxt < 0 or nxt >= len(f.blocks):
                i += 1
                continue
            cargs: list[int] = borrow_call_vregs(r.text)
            src_slot: int = ls_slot(v[i - 2])
            rv: int = fn_alloc(f)
            if src_slot >= 0 and src_slot < len(f.slot_ty):
                f.vtypes[rv] = f.slot_ty[src_slot]
            call: Rec = Rec()
            call.op = "call.rt"
            call.text = vs(rv) + " = call.rt pa_list_self_suffix(" + vs(cargs[1]) + ", " + vs(cargs[2]) + ", " + vs(cargs[3]) + ")"
            call.dst = rv
            call.typ = ""
            call.line = 0
            jmp: Rec = Rec()
            jmp.op = "jump"
            jmp.text = "jump bb" + str(nxt)
            jmp.dst = -1
            jmp.typ = ""
            jmp.line = 0
            del v[i:]
            del v[mk:i - 5]
            v.append(call)
            v.append(jmp)
            i += 1
        b += 1
