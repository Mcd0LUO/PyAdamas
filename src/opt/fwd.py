# ── R57 T-OPT：槽位转发 / 分支线程化 / 不可达块清理（C++ src/opt/forward.cpp 移植）──
#
# 移植来源：`src/opt/forward.cpp` 的 `forward_slot_loads`（C++ 槽 #8/#19 两次调度）与
# `forward_global_loads`（#10）。C++ 的 `forward_slot_loads` = 6 个子变换按固定顺序：
#
#   1) forward_within_blocks      块内 store.slot -> load.slot 转发（只发布尔槽）
#   2) forward_wide_slot_loads    窄口径宽类型转发（PYADAMAS_SLOT_FWD_WIDE 默认开）
#   3) forward_cross_block_slot_values  跨块槽值转发（PYADAMAS_SLOT_XBLOCK **默认关**）
#   4) forward_slot_copies        槽位拷贝传播（PYADAMAS_SLOT_COPY 默认开）
#   5) thread_branches            分支线程化（跳到 load+branch 块 -> 直接按值分支）
#   6) prune_unreachable / drop_dead_slot_stores / dce_function
#
# 本轮移植口径：默认 -O2 打开的 1/2/4/5/6 全量移植；3) 是 **opt-in 默认关**（C++
# slot_xblock_on() 只在环境变量非 0 时开），默认产物不含它，故 pa 侧暂不移植，并
# 在 --opt-report 里显式记 `xblock=off`（M2 默认口径一致；opt-in 面待后续轮）。
#
# 文本口径（R57 基础设施补齐后）：fn.vreg_ty 用 bce_vreg_tys 从 `; typ` 注解重建、
# 真实尺寸（含幽灵 vreg）由 ir_func_vreg_count 提供；fn.has_handlers 由 lower 进程内
# 交接的真实 flags（plain Python 参考实现走文本启发式：eh.* / try.*块 / for.iter.*）；
# fn.slot_owned/slot_unknown 对本 pass 的 int/bool 标量槽判据等价（保守方向一致）；
# fn.is_generator：canonical 语料无生成器。
# 验证（tools/selfhost_optpipe_check.py）：
#   [4] C++ 单 pass oracle（PYADAMAS_OPT_ORACLE=f）逐字节；g = forward_global_loads；
#   [5] 优化产物 as+cc 运行 stdout+rc == 未优化；
#   [6/7] changed 例数 + M2 进度。
#
# 拼接顺序（tools/selfhost_manifest.py opt 组）：opt_licm.py 之后（pass 调用在运行时
# 才发生，注册顺序不影响）。

# 统计：[forwarded, deleted_insts, pruned_blocks, changed_funcs]（opt_pipe 只消费最后
# 一元素 = changed_funcs）。

# 纯指令白名单（C++ optdetail::inst_is_pure 的逐条移植；DCE 只删这些）。
FWD_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
    "len", "index.get.unchecked", "field.get",
]

# C++ bin_is_safe_int：只有 add/sub/mul/and/or/xor 可删（div/mod/pow/shl/shr 可能抛/慢）。
FWD_BIN_SAFE_INT: list[str] = ["add", "sub", "mul", "and", "or", "xor"]
# C++ bin_is_safe_float：add/sub/mul（IEEE 舍入可复现，无异常）。
FWD_BIN_SAFE_FLOAT: list[str] = ["add", "sub", "mul"]
# Convert 的纯目标（C++ 保守口径：fn=nullptr 时整数目标一律「可能抛」不删）。
FWD_CONV_PURE_TYS: list[str] = ["bool", "float"]

# 宽口径转发不得跨过的指令（C++ slot_fwd_may_call 的 canonical 子集）。
FWD_MAY_CALL_OPS: list[str] = [
    "call", "call.direct", "call.rt", "call.extern", "vcall", "vcall.static",
    "super.vcall", "gen.yield", "gen.await", "list.new", "tuple.new",
    "obj.new", "index.get", "index.set", "convert", "setjmp", "import.module",
]

# C++ global_forward_safe 的白名单：这些运行时调用不重入用户代码，可跨过继续转发。
FWD_GLOBAL_SAFE_RT: list[str] = [
    "pa_rc_inc", "pa_rc_inc_unknown", "pa_rc_temp", "pa_rc_temp_take",
    "pa_rc_temp_unknown", "pa_rc_mark",
]

# 归约器：vreg -> vreg（C++ resolve 的定长 list 面；-1 = 无映射）。
def fwd_resolve_v(resolve: list[int], v: int) -> int:
    guard: int = 0
    while guard < 64:
        nv: int = resolve[v]
        if nv < 0:
            break
        v = nv
        guard += 1
    return v


# 把指令操作数里的 %from 换成 %to（文本级 vreg 精确匹配，不碰类型注解/行号）。
def fwd_replace_use(ins: IRInst, from_v: int, to_v: int) -> None:
    a: str = ins.args
    out: str = ""
    i: int = 0
    n: int = len(a)
    while i < n:
        c: str = a[i]
        if c == "%":
            j: int = i + 1
            while j < n:
                d: str = a[j]
                if d < "0" or d > "9":
                    break
                j += 1
            if j > i + 1:
                v: int = int(a[i + 1:j])
                if v == from_v:
                    out += "%" + str(to_v)
                else:
                    out += "%" + str(v)
                i = j
                continue
        out += c
        i += 1
    if out != a:
        ir_inst_set(ins, ins.dst, ins.dash, ins.op, out)


# slot/global 索引（C++ Inst::idx 的文本面）：load/global = 单 token；store = "<token>, %v"。
def fwd_mem_idx(ins: IRInst) -> int:
    p: int = ir_find_char(ins.args, ",", 0)
    tok: str = ins.args
    if p >= 0:
        tok = ir_strip(ins.args[:p])
    else:
        tok = ir_strip(tok)
    if len(tok) < 2:
        return -1
    if tok[0] != "s" and tok[0] != "g":
        return -1
    return int(tok[1:])


# load.slot/load.global 的槽号（C++ in.idx）。
def fwd_load_idx(ins: IRInst) -> int:
    if ins.op != "load.slot" and ins.op != "load.global":
        return -1
    if ins.op == "load.global":
        if len(ins.args) < 2 or ins.args[0] != "g":
            return -1
        return int(ins.args[1:])
    if len(ins.args) < 2 or ins.args[0] != "s":
        return -1
    return int(ins.args[1:])


# store.slot/store.global 的目标槽号（C++ in.idx 的文本面）。
def fwd_store_idx(ins: IRInst) -> int:
    return fwd_mem_idx(ins)


# 函数内当前 vreg 数（R57：含 lower 交来的真实尺寸/幽灵 vreg）。
def fwd_nv(f: IRFunc) -> int:
    return ir_func_vreg_count(f)


# 指令执行时可能抛异常（C++ opt_may_raise 的保守 nullptr 口径，只覆盖 DCE 用到的面）。
def fwd_may_raise(ins: IRInst) -> int:
    if ins.op == "convert":
        # 目标 bool/float 不抛；整数目标（含 int/u64）保守按可能抛。
        if ir_op_in(FWD_CONV_PURE_TYS, ins.typ) == 1:
            return 0
        return 1
    op: str = ins.op
    if op == "bin.div" or op == "bin.floordiv" or op == "bin.mod" or op == "bin.pow":
        return 1
    if op == "call" or op == "call.direct" or op == "call.rt" or op == "call.extern":
        return 1
    if op == "vcall" or op == "vcall.static" or op == "super.vcall":
        return 1
    if op == "index.get" or op == "index.set" or op == "setjmp":
        return 1
    if op == "bin.shl" or op == "bin.shr":
        # C++ bin_is_safe_int 不含移位：DCE 不删（PA 侧保守）。
        return 1
    return 0


# C++ optdetail::inst_is_pure 的 pa 面（DCE 删死指令的判据）。
def fwd_inst_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(FWD_PURE_OPS, op) == 1:
        return 1
    if len(op) >= 4 and op[:4] == "bin.":
        sub: str = op[4:]
        if ins.typ == "str" or ins.typ == "complex":
            return 0
        if ins.typ == "float":
            return 1 if ir_op_in(FWD_BIN_SAFE_FLOAT, sub) == 1 else 0
        return 1 if ir_op_in(FWD_BIN_SAFE_INT, sub) == 1 else 0
    if op == "convert":
        if ins.typ == "":
            return 0
        if ins.typ == "str":
            return 0
        if ir_op_in(FWD_CONV_PURE_TYS, ins.typ) == 1:
            return 1
        return 0
    return 0


# C++ dce_function：反复删「dst 没人读」的纯指令到不动点（使用计数精确递减）。
def fwd_dce_function(f: IRFunc) -> int:
    nv: int = fwd_nv(f)
    if nv == 0:
        return 0
    uses: list[int] = ir_zero_list(nv)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    uses[r] += 1
                k += 1
            ii += 1
        bi += 1
    deleted: int = 0
    changed: int = 1
    while changed == 1:
        changed = 0
        bi = 0
        while bi < len(f.blocks):
            insts = f.blocks[bi].insts
            keep: list[IRInst] = []
            ii = 0
            while ii < len(insts):
                ins: IRInst = insts[ii]
                dead: int = 0
                if ins.dst >= 0:
                    if ins.dst >= nv or uses[ins.dst] == 0:
                        if fwd_inst_pure(ins) == 1:
                            dead = 1
                if dead == 1:
                    k = 0
                    while k < len(ins.uses):
                        r = ins.uses[k]
                        if r >= 0 and r < nv:
                            uses[r] -= 1
                        k += 1
                    deleted += 1
                    changed = 1
                else:
                    keep.append(ins)
                ii += 1
            f.blocks[bi].insts = keep
            bi += 1
    return deleted


# ── 1) 块内 store.slot -> load.slot 转发（只发布尔临时槽）────────────────
def fwd_within_blocks(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nslots: int = len(f.slot_tys)
    addr_taken: list[int] = ir_zero_list(nslots)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].op == "slot.addr":
                si: int = fwd_mem_idx(insts[ii])
                if si >= 0 and si < nslots:
                    addr_taken[si] = 1
            ii += 1
        bi += 1
    # use_blocks：vreg -> 使用块列表（C++ use_blocks 的定长 list 面）。
    use_blocks: list[list[int]] = []
    v: int = 0
    while v < nv:
        use_blocks.append([])
        v += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_blocks[r].append(bi)
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        slot_val: list[int] = ir_minus_list(nslots)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "store.slot":
                si = fwd_store_idx(ins)
                if si >= 0 and si < nslots and addr_taken[si] == 0 and len(ins.uses) >= 1:
                    slot_val[si] = fwd_resolve_v(resolve, ins.uses[0])
            elif ins.op == "slot.addr":
                si = fwd_mem_idx(ins)
                if si >= 0 and si < nslots:
                    slot_val[si] = -1
            elif ins.op == "load.slot" and ins.dst >= 0:
                si = fwd_load_idx(ins)
                if si < 0 or si >= nslots:
                    ii += 1
                    continue
                to0: int = slot_val[si]
                if to0 < 0:
                    ii += 1
                    continue
                dst: int = ins.dst
                local: int = 1
                if len(use_blocks[dst]) == 0:
                    local = 0
                else:
                    k = 0
                    while k < len(use_blocks[dst]):
                        if use_blocks[dst][k] != bi:
                            local = 0
                            break
                        k += 1
                if local == 0:
                    ii += 1
                    continue
                to: int = fwd_resolve_v(resolve, to0)
                if to == dst:
                    ii += 1
                    continue
                dt: str = ""
                st: str = ""
                if dst < nv:
                    dt = vt[dst]
                if to >= 0 and to < nv:
                    st = vt[to]
                if dt == "" or st == "" or dt != st:
                    ii += 1
                    continue
                if dt != "bool":
                    ii += 1
                    continue
                resolve[dst] = to
                fwd_pos.append(ii)
                fwd_from.append(dst)
                fwd_to.append(to)
            ii += 1
        if len(fwd_pos) > 0:
            k = 0
            while k < len(fwd_pos):
                j: int = fwd_pos[k] + 1
                while j < len(insts):
                    fwd_replace_use(insts[j], fwd_from[k], fwd_to[k])
                    j += 1
                k += 1
            k = len(fwd_pos) - 1
            while k >= 0:
                insts.pop(fwd_pos[k])
                k -= 1
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


# ── 2) 窄口径宽类型转发（C++ forward_wide_slot_loads；默认开）──────────────
# 判据：装载结果全函数只读一次、读点紧跟（<=4 条）、写入点到读点无调用、源值单定义、
# 类型一致、只碰堆值（list/tuple/dict/set/类实例），str/bytes/bool/unknown 不碰。
def fwd_wide_slot_loads(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nslots: int = len(f.slot_tys)
    def_count: list[int] = ir_zero_list(nv)
    use_count: list[int] = ir_zero_list(nv)
    use_block: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                def_count[ins.dst] += 1
            k: int = 0
            while k < len(ins.uses):
                r: int = ins.uses[k]
                if r >= 0 and r < nv:
                    use_count[r] += 1
                    use_block[r] = bi
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        slot_v: list[int] = ir_minus_list(nslots)
        slot_p: list[int] = ir_minus_list(nslots)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins = insts[ii]
            if ins.op == "store.slot":
                si: int = fwd_store_idx(ins)
                if si >= 0 and si < nslots and len(ins.uses) >= 1:
                    slot_v[si] = fwd_resolve_v(resolve, ins.uses[0])
                    slot_p[si] = ii
                ii += 1
                continue
            if ins.op == "slot.addr":
                si = fwd_mem_idx(ins)
                if si >= 0 and si < nslots:
                    slot_v[si] = -1
                    slot_p[si] = -1
                ii += 1
                continue
            if ins.op != "load.slot" or ins.dst < 0:
                ii += 1
                continue
            si = fwd_load_idx(ins)
            if si < 0 or si >= nslots:
                ii += 1
                continue
            if slot_v[si] < 0:
                ii += 1
                continue
            spos: int = slot_p[si]
            to: int = fwd_resolve_v(resolve, slot_v[si])
            dst: int = ins.dst
            if to < 0 or to == dst:
                ii += 1
                continue
            if to >= nv or dst >= nv:
                ii += 1
                continue
            dt: str = vt[dst]
            st: str = vt[to]
            if dt == "" or st == "" or dt != st:
                ii += 1
                continue
            if dt == "bool" or dt == "unknown":
                ii += 1
                continue
            if bce_ty_heap(dt) == 0:
                ii += 1
                continue
            if dt == "str" or dt == "bytes":
                ii += 1
                continue
            if use_count[dst] != 1:
                ii += 1
                continue
            if use_block[dst] != bi:
                ii += 1
                continue
            if def_count[to] != 1:
                ii += 1
                continue
            # 唯一读点：装载之后 <=4 条；且读点距写入点 <=6 条。
            upos: int = -1
            j: int = ii + 1
            while j < len(insts):
                nx: IRInst = insts[j]
                k = 0
                hit: int = 0
                while k < len(nx.uses):
                    if nx.uses[k] == dst:
                        hit = 1
                        break
                    k += 1
                if hit == 1:
                    upos = j
                    break
                j += 1
            if upos < 0 or upos - ii > 4 or upos - spos > 6:
                ii += 1
                continue
            bad: int = 0
            j = spos + 1
            while j < upos:
                if ir_op_in(FWD_MAY_CALL_OPS, insts[j].op) == 1:
                    bad = 1
                    break
                if insts[j].dst == to:
                    bad = 1
                    break
                j += 1
            if bad == 1:
                ii += 1
                continue
            resolve[dst] = to
            fwd_pos.append(ii)
            fwd_from.append(dst)
            fwd_to.append(to)
            ii += 1
        if len(fwd_pos) > 0:
            k = 0
            while k < len(fwd_pos):
                j = fwd_pos[k] + 1
                while j < len(insts):
                    fwd_replace_use(insts[j], fwd_from[k], fwd_to[k])
                    j += 1
                k += 1
            k = len(fwd_pos) - 1
            while k >= 0:
                insts.pop(fwd_pos[k])
                k -= 1
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


# ── 4) 槽位拷贝传播（C++ forward_slot_copies；PYADAMAS_SLOT_COPY 默认开）──
# dataflow：块级「d 的值 == s 的值」必须映射；相邻 load.slot s + store.slot d 建立 d->s。
# State = 按 d 升序的扁平 [d0,s0,d1,s1,...]（C++ std::map<int,int> 的定长 list 面，
# 扁平编码避免 list[list[list]] 类型嵌套；比较用 bce_lists_eq）。
def fwd_state_copy(st: list[int]) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i < len(st):
        out.append(st[i])
        i += 1
    return out


# C++ State::erase(d) + 擦掉所有 value == d 的映射。
def fwd_state_kill(st: list[int], d: int) -> None:
    out: list[int] = []
    i: int = 0
    while i + 1 < len(st):
        k: int = st[i]
        v: int = st[i + 1]
        if k != d and v != d:
            out.append(k)
            out.append(v)
        i += 2
    while len(st) > 0:
        st.pop()
    i = 0
    while i < len(out):
        st.append(out[i])
        i += 1


# C++ st[d] = s（std::map 有序：按 key 插入保持升序）。
def fwd_state_set(st: list[int], d: int, s: int) -> None:
    out: list[int] = []
    done: int = 0
    i: int = 0
    while i + 1 < len(st):
        k: int = st[i]
        if k == d:
            out.append(d)
            out.append(s)
            done = 1
        elif done == 0 and k > d:
            out.append(d)
            out.append(s)
            done = 1
            out.append(k)
            out.append(st[i + 1])
        else:
            out.append(k)
            out.append(st[i + 1])
        i += 2
    if done == 0:
        out.append(d)
        out.append(s)
    while len(st) > 0:
        st.pop()
    i = 0
    while i < len(out):
        st.append(out[i])
        i += 1


# 交错：前驱出状态的交集（只保留两边一致的映射）。C++ std::map 相等 == 对列表相等。
def fwd_state_meet(cur: list[int], po: list[int]) -> list[int]:
    out: list[int] = []
    i: int = 0
    while i + 1 < len(cur):
        d: int = cur[i]
        s: int = cur[i + 1]
        k: int = 0
        while k + 1 < len(po):
            if po[k] == d:
                if po[k + 1] == s:
                    out.append(d)
                    out.append(s)
                break
            k += 2
        i += 2
    return out


# 标量槽判据（C++ scalar_slot：非 owned/unknown 的 int/bool 槽；文本面用槽类型等价）。
def fwd_scalar_slot(slot_tys: list[str], s: int) -> int:
    if s < 0 or s >= len(slot_tys):
        return 0
    t: str = slot_tys[s]
    if t == "int" or t == "bool":
        return 1
    return 0


# 一条指令对状态的影响（C++ step）：写槽 d 杀映射；相邻 load s + store d 建立 d->s。
def fwd_copy_step(st: list[int], insts: list[IRInst], i: int,
                 slot_tys: list[str]) -> None:
    ins: IRInst = insts[i]
    if ins.op != "store.slot":
        return
    d: int = fwd_store_idx(ins)
    if d < 0:
        return
    fwd_state_kill(st, d)
    if i == 0:
        return
    prev: IRInst = insts[i - 1]
    if prev.op != "load.slot" or prev.dst < 0:
        return
    if len(ins.uses) < 1 or prev.dst != ins.uses[0]:
        return
    s: int = fwd_load_idx(prev)
    if s < 0 or s == d:
        return
    if fwd_scalar_slot(slot_tys, s) == 0 or fwd_scalar_slot(slot_tys, d) == 0:
        return
    if slot_tys[s] != slot_tys[d]:
        return
    fwd_state_set(st, d, s)


# C++ forward_slot_copies：返回 1 = 改写过读点。
def fwd_slot_copies(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    if ir_func_has_handlers(f) == 1:
        return 0
    nslots: int = len(f.slot_tys)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        if len(insts) == 0:
            return 0
        ii: int = 0
        while ii < len(insts):
            if insts[ii].op == "slot.addr":
                return 0
            ii += 1
        last: IRInst = insts[len(insts) - 1]
        # R61：C++ 门禁用 is_terminator(const Inst&)（noreturn 运行时调用也算终止，
        # src/ir/types.h:144）—— bce_terminator 同口径（生成器已被上方 has_handlers 排除）。
        if bce_terminator(last) == 0:
            return 0
        bi += 1
    preds: list[list[int]] = []
    bi = 0
    while bi < nb:
        preds.append([])
        bi += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        last = insts[len(insts) - 1]
        tg: list[int] = ir_inst_bb_targets(last)
        k: int = 0
        while k < len(tg):
            t: int = tg[k]
            if t >= 0 and t < nb:
                preds[t].append(bi)
            k += 1
        bi += 1
    in_st: list[list[int]] = []
    out_st: list[list[int]] = []
    bi = 0
    while bi < nb:
        in_st.append([])
        out_st.append([])
        bi += 1
    converged: int = 0
    it: int = 0
    while it < nb * 4 + 8:
        changed: int = 0
        bi = 0
        while bi < nb:
            st: list[int] = []
            if bi != 0:
                first: int = 1
                k = 0
                while k < len(preds[bi]):
                    po: list[int] = out_st[preds[bi][k]]
                    if first == 1:
                        st = fwd_state_copy(po)
                        first = 0
                    else:
                        st = fwd_state_meet(st, po)
                    k += 1
            no: list[int] = fwd_state_copy(st)
            insts = f.blocks[bi].insts
            slot_tys: list[str] = f.slot_tys
            ii = 0
            while ii < len(insts):
                fwd_copy_step(no, insts, ii, slot_tys)
                ii += 1
            if bce_lists_eq(st, in_st[bi]) == 0:
                in_st[bi] = fwd_state_copy(st)
                changed = 1
            if bce_lists_eq(no, out_st[bi]) == 0:
                out_st[bi] = fwd_state_copy(no)
                changed = 1
            bi += 1
        if changed == 0:
            converged = 1
            break
        it += 1
    if converged == 0:
        return 0
    rw_b: list[int] = []
    rw_i: list[int] = []
    rw_to: list[int] = []
    bi = 0
    while bi < nb:
        st = fwd_state_copy(in_st[bi])
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "load.slot":
                s: int = fwd_load_idx(ins)
                if s >= 0:
                    k = 0
                    while k + 1 < len(st):
                        if st[k] == s:
                            if st[k + 1] != s:
                                rw_b.append(bi)
                                rw_i.append(ii)
                                rw_to.append(st[k + 1])
                            break
                        k += 2
            fwd_copy_step(st, insts, ii, f.slot_tys)
            ii += 1
        bi += 1
    if len(rw_b) == 0:
        return 0
    k = 0
    while k < len(rw_b):
        ins = f.blocks[rw_b[k]].insts[rw_i[k]]
        ir_inst_set(ins, ins.dst, ins.dash, ins.op, "s" + str(rw_to[k]))
        k += 1
    return 1

# ── 5) 分支线程化（C++ thread_branches）────────────────────────────────
# C 块只做 load.slot s + branch，且装载值只在 C 里用；P 块在 jump/branch 之前刚
# 把同一个值写进同一个槽 -> 直接按该值分支。
def fwd_thread_branches(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    use_count: list[int] = ir_zero_list(nv)
    first_block: list[int] = ir_minus_list(nv)
    last_block: list[int] = ir_minus_list(nv)
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_count[r] += 1
                    if first_block[r] < 0:
                        first_block[r] = bi
                    last_block[r] = bi
                k += 1
            ii += 1
        bi += 1
    has_info: list[int] = ir_zero_list(nb)
    info_slot: list[int] = ir_minus_list(nb)
    info_t1: list[int] = ir_minus_list(nb)
    info_t2: list[int] = ir_minus_list(nb)
    ci: int = 0
    while ci < nb:
        insts = f.blocks[ci].insts
        if len(insts) == 2:
            if insts[0].op == "load.slot" and insts[1].op == "branch":
                ld: IRInst = insts[0]
                br: IRInst = insts[1]
                dst: int = ld.dst
                if dst >= 0 and len(br.uses) >= 1 and br.uses[0] == dst:
                    local: int = 0
                    if use_count[dst] > 0:
                        if first_block[dst] == ci and last_block[dst] == ci:
                            local = 1
                    tg: list[int] = ir_inst_bb_targets(br)
                    if local == 1 and len(tg) == 2 and tg[0] >= 0 and tg[1] >= 0:
                        has_info[ci] = 1
                        info_slot[ci] = fwd_load_idx(ld)
                        info_t1[ci] = tg[0]
                        info_t2[ci] = tg[1]
        ci += 1
    changed: int = 0
    pi: int = 0
    while pi < nb:
        insts = f.blocks[pi].insts
        if len(insts) < 2:
            pi += 1
            continue
        last: IRInst = insts[len(insts) - 1]
        prev: IRInst = insts[len(insts) - 2]
        if prev.op != "store.slot" or len(prev.uses) < 1:
            pi += 1
            continue
        sidx: int = fwd_store_idx(prev)
        if sidx < 0:
            pi += 1
            continue
        pv: int = prev.uses[0]
        if last.op == "jump":
            tg = ir_inst_bb_targets(last)
            if len(tg) == 1 and tg[0] >= 0 and tg[0] < nb and has_info[tg[0]] == 1:
                tgt: int = tg[0]
                if sidx == info_slot[tgt]:
                    e: IRInst = IRInst()
                    ir_inst_set(e, -1, 0, "branch",
                                "%" + str(pv) + ", bb" + str(info_t1[tgt]) +
                                ", bb" + str(info_t2[tgt]))
                    insts[len(insts) - 1] = e
                    changed = 1
                    pi += 1
                    continue
        if last.op == "branch" and len(last.uses) >= 1 and last.uses[0] == pv:
            tg = ir_inst_bb_targets(last)
            if len(tg) == 2:
                t1: int = tg[0]
                t2: int = tg[1]
                nt1: int = t1
                nt2: int = t2
                if t1 >= 0 and t1 < nb and has_info[t1] == 1 and sidx == info_slot[t1]:
                    nt1 = info_t1[t1]
                if t2 >= 0 and t2 < nb and has_info[t2] == 1 and sidx == info_slot[t2]:
                    nt2 = info_t2[t2]
                if nt1 != t1 or nt2 != t2:
                    ir_inst_set(last, last.dst, last.dash, last.op,
                                "%" + str(pv) + ", bb" + str(nt1) + ", bb" + str(nt2))
                    changed = 1
        pi += 1
    return changed


# ── prune_unreachable（C++ 同函数）：删入口不可达块；eh.landing.pad / eh.end 块保留。
def fwd_prune_unreachable(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    reach: list[int] = ir_zero_list(nb)
    work: list[int] = []
    reach[0] = 1
    work.append(0)
    b: int = 0
    while b < nb:
        insts: list[IRInst] = f.blocks[b].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            # R75 realign-exc：stage0 opt/forward.cpp prune_unreachable 的根集合补
            # EhBegin（finally 正常出口整体不可达时，嵌套 try 的保护区要成组保留）。
            if op == "eh.landing.pad" or op == "eh.end" or op == "eh.begin":
                if reach[b] == 0:
                    reach[b] = 1
                    work.append(b)
                break
            ii += 1
        b += 1
    while len(work) > 0:
        bi: int = work.pop()
        insts = f.blocks[bi].insts
        if len(insts) == 0:
            continue
        last: IRInst = insts[len(insts) - 1]
        tg: list[int] = ir_inst_bb_targets(last)
        k: int = 0
        while k < len(tg):
            t: int = tg[k]
            if t >= 0 and t < nb and reach[t] == 0:
                reach[t] = 1
                work.append(t)
            k += 1
    all_reach: int = 1
    b = 0
    while b < nb:
        if reach[b] == 0:
            all_reach = 0
            break
        b += 1
    if all_reach == 1:
        return 0
    remap: list[int] = ir_minus_list(nb)
    kept: list[IRBlock] = []
    b = 0
    while b < nb:
        if reach[b] == 1:
            remap[b] = len(kept)
            kept.append(f.blocks[b])
        b += 1
    f.blocks = kept
    b = 0
    while b < len(f.blocks):
        insts = f.blocks[b].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "jump":
                t = ir_parse_bb(ins.args)
                if t >= 0 and t < nb:
                    ir_inst_set(ins, -1, 0, "jump", "bb" + str(remap[t]))
            elif ins.op == "branch":
                tg = ir_inst_bb_targets(ins)
                if len(tg) == 2:
                    nt1 = tg[0]
                    nt2 = tg[1]
                    if nt1 >= 0 and nt1 < nb:
                        nt1 = remap[nt1]
                    if nt2 >= 0 and nt2 < nb:
                        nt2 = remap[nt2]
                    if len(ins.uses) >= 1:
                        ir_inst_set(ins, ins.dst, ins.dash, ins.op,
                                    "%" + str(ins.uses[0]) + ", bb" + str(nt1) +
                                    ", bb" + str(nt2))
            ii += 1
        b += 1
    return 1


# ── drop_dead_slot_stores（C++ 同函数）：没有 load/slot.addr 读者的写槽删掉。
def fwd_drop_dead_slot_stores(f: IRFunc) -> int:
    nslots: int = len(f.slot_tys)
    live: list[int] = ir_zero_list(nslots)
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "load.slot" or op == "slot.addr":
                s: int = fwd_mem_idx(insts[ii])
                if s >= 0 and s < nslots:
                    live[s] = 1
            ii += 1
        bi += 1
    deleted: int = 0
    bi = 0
    while bi < len(f.blocks):
        insts = f.blocks[bi].insts
        keep: list[IRInst] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            drop: int = 0
            if ins.op == "store.slot":
                s = fwd_store_idx(ins)
                if s >= 0 and s < nslots and live[s] == 0:
                    drop = 1
            if drop == 1:
                deleted += 1
            else:
                keep.append(ins)
            ii += 1
        f.blocks[bi].insts = keep
        bi += 1
    return deleted


# ── forward_slot_loads 总入口（C++ 同名函数）：子变换顺序逐条照搬。
# 返回 [forwarded, deleted, pruned, changed]。
def fwd_slot_loads_function(f: IRFunc) -> list[int]:
    if len(f.blocks) == 0:
        return [0, 0, 0, 0]
    fw: int = fwd_within_blocks(f)
    fw += fwd_wide_slot_loads(f)
    # 3) forward_cross_block_slot_values（PYADAMAS_SLOT_XBLOCK）：C++ 默认关，
    #    默认 -O2 产物不含它 -> pa 侧本轮不移植（opt-in 面待后续轮）。
    # C++ 侧 PYADAMAS_SLOT_COPY 默认开（=0 逐字节回退是 opt-in A/B 面，pa 本轮
    # 不接线，默认口径与 C++ 默认一致）。
    copies: int = fwd_slot_copies(f)
    threaded: int = fwd_thread_branches(f)
    pruned: int = fwd_prune_unreachable(f)
    deleted: int = fwd_drop_dead_slot_stores(f)
    if copies == 1:
        deleted += fwd_dce_function(f)
    changed: int = 0
    if fw > 0 or copies == 1 or threaded == 1 or pruned == 1 or deleted > 0:
        changed = 1
    return [fw, deleted, pruned, changed]


# ── forward_global_loads（C++ 同名；槽 #10）────────────────────────────
# 块内 store.global -> load.global 转发：只跨过不重入用户代码的 RC 记账。
def fwd_global_loads_function(f: IRFunc) -> int:
    nb: int = len(f.blocks)
    if nb == 0:
        return 0
    nv: int = fwd_nv(f)
    vt: list[str] = bce_vreg_tys(f)
    nglob: int = fwd_global_count(f)
    use_blocks: list[list[int]] = []
    v: int = 0
    while v < nv:
        use_blocks.append([])
        v += 1
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                r: int = insts[ii].uses[k]
                if r >= 0 and r < nv:
                    use_blocks[r].append(bi)
                k += 1
            ii += 1
        bi += 1
    total_fwd: int = 0
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        gval: list[int] = ir_minus_list(nglob)
        resolve: list[int] = ir_minus_list(nv)
        fwd_pos: list[int] = []
        fwd_from: list[int] = []
        fwd_to: list[int] = []
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "store.global":
                gi: int = fwd_store_idx(ins)
                if gi >= 0 and gi < nglob and len(ins.uses) >= 1:
                    gval[gi] = fwd_resolve_v(resolve, ins.uses[0])
            elif ins.op == "global.addr":
                gi = fwd_mem_idx(ins)
                if gi >= 0 and gi < nglob:
                    gval[gi] = -1
            elif ins.op == "load.global" and ins.dst >= 0:
                gi = fwd_load_idx(ins)
                if gi < 0 or gi >= nglob:
                    ii += 1
                    continue
                if gval[gi] < 0:
                    ii += 1
                    continue
                dst: int = ins.dst
                local: int = 1
                if len(use_blocks[dst]) == 0:
                    local = 0
                else:
                    k = 0
                    while k < len(use_blocks[dst]):
                        if use_blocks[dst][k] != bi:
                            local = 0
                            break
                        k += 1
                if local == 0:
                    ii += 1
                    continue
                to: int = fwd_resolve_v(resolve, gval[gi])
                if to < 0 or to == dst:
                    ii += 1
                    continue
                dt: str = ""
                st: str = ""
                if dst < nv:
                    dt = vt[dst]
                if to >= 0 and to < nv:
                    st = vt[to]
                if dt == "" or st == "" or dt != st:
                    ii += 1
                    continue
                resolve[dst] = to
                fwd_pos.append(ii)
                fwd_from.append(dst)
                fwd_to.append(to)
            elif fwd_global_safe(ins) == 0:
                v = 0
                while v < nglob:
                    gval[v] = -1
                    v += 1
            ii += 1
        if len(fwd_pos) > 0:
            k = 0
            while k < len(fwd_pos):
                j: int = fwd_pos[k] + 1
                while j < len(insts):
                    fwd_replace_use(insts[j], fwd_from[k], fwd_to[k])
                    j += 1
                k += 1
            k = len(fwd_pos) - 1
            while k >= 0:
                insts.pop(fwd_pos[k])
                k -= 1
            total_fwd += len(fwd_pos)
        bi += 1
    return total_fwd


# 模块 globals 数（文本头 "; globals: N" 的 parse 值；缺省按 g 下标最大值+1）。
def fwd_global_count(f: IRFunc) -> int:
    n: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            op: str = insts[ii].op
            if op == "load.global" or op == "store.global" or op == "global.addr":
                gi: int = fwd_mem_idx(insts[ii])
                if gi + 1 > n:
                    n = gi + 1
            ii += 1
        bi += 1
    return n


# C++ global_forward_safe：只放行 RC 记账调用，其余调用/分配一律清缓存。
def fwd_global_safe(ins: IRInst) -> int:
    op: str = ins.op
    if op == "call.rt":
        nm: str = bce_rt_name(ins)
        if ir_op_in(FWD_GLOBAL_SAFE_RT, nm) == 1:
            return 1
        return 0
    if op == "call" or op == "call.direct" or op == "call.extern":
        return 0
    if op == "vcall" or op == "vcall.static" or op == "super.vcall":
        return 0
    if op == "gen.yield" or op == "gen.await":
        return 0
    return 1


# ── pass 入口（ir_run_pass dispatch）────────────────────────────────
def opt_pass_forward_slot_loads(m: IRModule) -> list[int]:
    fw: int = 0
    deleted: int = 0
    pruned: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        r: list[int] = fwd_slot_loads_function(m.funcs[fi])
        fw += r[0]
        deleted += r[1]
        pruned += r[2]
        changed_funcs += r[3]
        fi += 1
    m.stats.forward[0] += fw
    m.stats.forward[1] += deleted
    m.stats.forward[2] += pruned
    m.stats.forward[3] += changed_funcs
    return [fw, deleted, pruned, changed_funcs]


def opt_pass_forward_global_loads(m: IRModule) -> list[int]:
    fw: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = fwd_global_loads_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        fw += n
        fi += 1
    m.stats.forward[0] += fw
    m.stats.forward[3] += changed_funcs
    return [fw, 0, 0, changed_funcs]


# 文本级入口（harness / plain Python 双实现复用）。
def opt_fwd_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_forward_slot_loads(m)
    return ir_emit_text(m)


def opt_fwg_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_forward_global_loads(m)
    return ir_emit_text(m)


# --opt-report 摘要。
def opt_fwd_report(stats: OptStats) -> str:
    return ("opt=forward_slot_loads forwarded=" + str(stats.forward[0]) +
            " deleted=" + str(stats.forward[1]) + " pruned_blocks=" + str(stats.forward[2]) +
            " changed_funcs=" + str(stats.forward[3]) + " xblock=off")


def opt_fwg_report(stats: OptStats) -> str:
    return ("opt=forward_global_loads forwarded=" + str(stats.forward[0]) +
            " changed_funcs=" + str(stats.forward[3]))
