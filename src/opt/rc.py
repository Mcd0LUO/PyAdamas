# ── c T-OPT：RC 冗余消除 / RC 惰性值消除（C++ cpp-final:src/opt/rc.cpp 移植）──
#
# 移植来源：`cpp-final:src/opt/rc.cpp` 的三个 pass（C++ PASS-ORDER 槽 #27/#29/#30）：
#   rc_redundant_pairs   （#27）temp(v) … temp_take(v) 成对抵消（相邻 + 同块安全区间）
#   rc_immortal_elide    （#30）恒 immortal / NULL 值上的 inc/dec/temp 是空操作 -> 删除；
# 尾部调 rc_mark_elide（mark/cleanup 空区间消除，同文件）
# rc_unknown_specialize（#29，追加）unknown 版 dec 特化成普通 dec：唯一实参 vreg
#                        的静态类型已知为堆类型（list/str/dict/tuple/class/…）时，
#                        pa_rc_dec_unknown 的「小整数排除 + 堆注册表查询」全是冗余
#                        （静态类型已保证是堆指针或 0，pa_rc_dec 对 NULL 安全）。
#
# 判据逐条对应（C++ 版本见 rc.cpp）：
#   * rc_redundant_pairs：touches_temp_stack = RcTemp/RcTempTake/RcCleanup；
#     safe_between_temp_and_take = 纯内存写白名单 + optdetail::inst_is_pure；
#   * rc_immortal_elide：has_handlers / is_generator / alt_entry_block 门禁，
#     Setjmp / EhLandingPad 直接放弃，cand 槽 = ir_is_heap(slot_ty) 且非形参/
#     非 env 槽/不取址，stat vreg = 单字节 ASCII str 字面量 / int 0 / str[str]
#     下标结果 + Mov 常量传播到不动点，块级 must 数据流（入口 cand、其余前驱交），
#     重写按收敛后的块入口状态删 RC 调用；最后 rc_mark_elide。
#
# 文本不可见信息的交接（与 ir_optmeta.py 的 vreg_size/handler_flags 同机制）：
#   1) 字符串池 is_bytes：C++ char_tab_const 要求 `!lit.is_bytes`；canonical IR dump
#      **不打印** is_bytes，单字节 ASCII bytes 字面量与 str 字面量文本相同。
#      -> lower 在进程内交来每串 bytes 标志（IR_STR_BYTES / ir_str_is_bytes）；
#         无交接（plain Python 参考实现）按 is_bytes=0 退回文本口径。
#   2) env_slot：C++ 在 cand 里显式排除 fn.env_slot；本实现不需要——lower 分配 env
#      槽类型固定为 unknown，ir_is_heap(unknown)=false 已排除（文本口径等价）。
#   3) is_generator / alt_entry_block：canonical 455 语料实测无生成器（pa canonical
# 路径也不支持 yield）；version_bounds_affine 在语料命中 0（实测），
#      alt_entry_block 恒 0。两个门禁在 --opt=pipe 默认语料上不改变结果；
#      非语料输入若出现生成器/ILV 第二入口，需补 lower/ilv 交接（风险已记报告）。
#   4) DictTryGet 的写槽由融合时在 IRInst.rw_slot 交接，文本重解析后保守清除。
#
# 验证：tools/selfhost_rc_check.py 的 C++ 单 pass oracle（PYADAMAS_OPT_ORACLE=r/m）
# 455/455 逐字节；opt_pipe 的 #27/#30 槽接上后 M2 逐字节进度 +2 槽。
#
# 拼接顺序（tools/selfhost_manifest.py opt 组）：opt_fwd.py 之后、opt_pipe.py 之前
# （复用 opt_bce.py 的 bce_rt_name/bce_slot_index/bce_vreg_tys 文本分析；调用发生在
# 模块加载完成之后，opt_pipe 的顺序表只引用 pass 名）。

# 统计：[deleted_insts, pairs_or_mark, 0, changed_funcs]（opt_pipe 只消费最后一元素）。

# C++ RtFn 名称（cpp-final:src/ir/rtfn_names.h）——canonical IR 文本的 call.rt 实参里是符号名。
RC_RT_TEMP: str = "pa_rc_temp"
RC_RT_TEMP_UNKNOWN: str = "pa_rc_temp_unknown"
RC_RT_TEMP_TAKE: str = "pa_rc_temp_take"
RC_RT_MARK: str = "pa_rc_mark"
RC_RT_CLEANUP: str = "pa_rc_cleanup"
RC_RT_DEC: str = "pa_rc_dec"
RC_RT_DEC_UNKNOWN: str = "pa_rc_dec_unknown"

# C++ touches_temp_stack（RcTemp/RcTempTake/RcCleanup）。
RC_TEMP_STACK_RT: list[str] = ["pa_rc_temp", "pa_rc_temp_take", "pa_rc_cleanup"]

# rc_immortal_elide 的「本函数有 RC 调用」扫描集（C++ switch 七项）。
RC_ANY_RT: list[str] = [
    "pa_rc_inc", "pa_rc_dec", "pa_rc_inc_unknown", "pa_rc_dec_unknown",
    "pa_rc_temp", "pa_rc_temp_unknown", "pa_rc_temp_take",
]

# safe_between_temp_and_take 的显式放行集（纯内存写；写不分配/不减引用）。
RC_SAFE_WRITE_OPS: list[str] = [
    "store.slot", "store.global", "store.extern", "field.set", "ptr.store",
    "index.set.unchecked",
]

# optdetail::inst_is_pure 的 op 白名单（Bin/Convert 另按类型判）。
RC_PURE_OPS: list[str] = [
    "const.int", "const.float", "const.str", "const.none", "const.big",
    "func.addr", "func.code", "mov", "load.slot", "load.global",
    "load.extern", "un.neg", "un.pos", "un.bitnot", "un.not",
    "cmp.eq", "cmp.ne", "cmp.lt", "cmp.le", "cmp.gt", "cmp.ge",
    "len", "index.get.unchecked", "field.get", "ptr.load",
]
RC_SAFE_INT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul", "bin.and",
                               "bin.or", "bin.xor"]
RC_SAFE_FLOAT_BINS: list[str] = ["bin.add", "bin.sub", "bin.mul"]
RC_BIN_OPS: list[str] = [
    "bin.add", "bin.sub", "bin.mul", "bin.div", "bin.floordiv", "bin.mod",
    "bin.pow", "bin.and", "bin.or", "bin.xor", "bin.shl", "bin.shr",
]

# C++ ir_is_heap 的非堆 kind 显示名（cpp-final:src/common/type.h 的 ty_kind_traits + Optional 递归）：
# unknown/None/bool/int/定宽整数/float/method/ptr/dylib/Template 之外一律按堆。
RC_NONHEAP_TYS: list[str] = [
    "unknown", "None", "bool", "int", "i8", "i16", "i32", "u8", "u16",
    "u32", "u64", "float", "dylib", "Template",
]
RC_FIXED_INTS: list[str] = ["i8", "i16", "i32", "u8", "u16", "u32", "u64"]


# ── 文本分析小工具 ────────────────────────────────────────────────
# call.rt 的运行时符号名（args 形如 "pa_rc_inc(%6)"；复用 opt_bce 的同口径解析）。
def rc_rt_name(ins: IRInst) -> str:
    return bce_rt_name(ins)


def rc_invalidate_write(ins: IRInst, cur: list[int]) -> None:
    # DictTryGet 经指针把借用值写进槽。若错当初始空槽，会删掉命中分支的 retain。
    if ins.rw_slot >= 0 and ins.rw_slot < len(cur):
        cur[ins.rw_slot] = 0
    elif rc_rt_name(ins) == "pa_dict_try_get" or rc_rt_name(ins) == "pa_dict_try_get_str":
        # 文本反序列化没有槽号，宁可保留 RC。
        s: int = 0
        while s < len(cur):
            cur[s] = 0
            s += 1


# C++ in.args.size()（canonical IR 的 call.rt 实参全是 vreg；文本按 % 扫描即个数）。
def rc_arg_count(ins: IRInst) -> int:
    return len(ins.uses)


# 单 vreg 实参（C++ args.size()==1 后取 args[0]）。
def rc_single_arg(ins: IRInst) -> int:
    if len(ins.uses) != 1:
        return -1
    return ins.uses[0]


# C++ ir_is_heap 的 pa 文本面：Optional（"X | None"）递归判 sub[0]；Union（Unknown
# kind，"A | B"）非堆；其余非堆白名单之外按堆（类名/容器/func/异常/模块对象…）。
def rc_ty_heap(t: str) -> int:
    if t == "":
        return 0
    p: int = ir_find_sub(t, " | ")
    if p >= 0:
        if len(t) >= 7 and t.endswith(" | None"):
            return rc_ty_heap(t[:p])
        return 0
    if ir_op_in(RC_NONHEAP_TYS, t) == 1:
        return 0
    if len(t) >= 7 and t.startswith("method "):
        return 0
    if t == "ptr" or t.startswith("ptr["):
        return 0
    return 1


# optdetail::inst_is_pure 的逐条移植（text 口径：null 类型 = 无 " ; typ" 注解）。
def rc_inst_is_pure(ins: IRInst) -> int:
    op: str = ins.op
    if ir_op_in(RC_PURE_OPS, op) == 1:
        return 1
    if ir_op_in(RC_BIN_OPS, op) == 1:
        t: str = ins.typ
        if t == "str" or t == "complex":
            return 0
        if t == "float":
            return ir_op_in(RC_SAFE_FLOAT_BINS, op)
        return ir_op_in(RC_SAFE_INT_BINS, op)
    if op == "convert":
        t = ins.typ
        if t == "":
            return 0
        if t == "str" or t == "int":
            return 0
        if t == "bool" or t == "float":
            return 1
        return ir_op_in(RC_FIXED_INTS, t)
    return 0


# C++ touches_temp_stack。
def rc_touches_temp_stack(ins: IRInst) -> int:
    if ins.op != "call.rt":
        return 0
    return ir_op_in(RC_TEMP_STACK_RT, rc_rt_name(ins))


# C++ safe_between_temp_and_take。
def rc_safe_between(ins: IRInst) -> int:
    if ir_op_in(RC_SAFE_WRITE_OPS, ins.op) == 1:
        return 1
    return rc_inst_is_pure(ins)


# const.str 的字符串池下标（args "#N"）。
def rc_str_index(ins: IRInst) -> int:
    a: str = ins.args
    if len(a) < 2 or a[0] != "#":
        return -1
    return ir_parse_int_text(a[1:], "rc const.str index")


# char_tab_const：单字节 ASCII 的 **str** 字面量（bytes 不算；见文件头 1）。
def rc_char_tab_const(m: IRModule, idx: int) -> int:
    if idx < 0 or idx >= len(m.strings):
        return 0
    if ir_str_is_bytes(m, idx) == 1:
        return 0
    t: str = m.strings[idx].text
    if len(t) != 1:
        return 0
    if ord(t[0]) < 128:
        return 1
    return 0


# ── rc_redundant_pairs（C++ #27）────────────────────────────────────
# 形态 1b（0.532）：同块 temp(v) … take(v)，中间只允许不碰临时栈、不分配/不抛的
# 指令；形态 1：严格相邻的两条。两轮循环与 C++ 的 for/erase/--i 语义逐字对应
# （第一轮在「temp 之后全是安全指令」时 break 出外层的边界行为也一致）。
def rc_redundant_pairs_function(f: IRFunc) -> int:
    deleted: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        ins: list[IRInst] = f.blocks[bi].insts
        i: int = 0
        while i + 1 < len(ins):
            a: IRInst = ins[i]
            if a.op == "call.rt" and rc_rt_name(a) == RC_RT_TEMP and rc_arg_count(a) == 1:
                j: int = i + 1
                while j < len(ins):
                    if rc_touches_temp_stack(ins[j]) == 1:
                        break
                    if rc_safe_between(ins[j]) == 0:
                        break
                    j += 1
                if j >= len(ins):
                    break
                c: IRInst = ins[j]
                if (c.op == "call.rt" and rc_rt_name(c) == RC_RT_TEMP_TAKE and
                        rc_arg_count(c) == 1 and rc_single_arg(c) == rc_single_arg(a)):
                    ins.pop(j)
                    ins.pop(i)
                    deleted += 1
                    if i > 0:
                        i -= 1
                    i += 1
                    continue
            i += 1
        # 严格相邻形态（C++ 第二轮；第一轮已覆盖绝大多数，保留逐字对应）。
        i = 0
        while i + 1 < len(ins):
            a = ins[i]
            c = ins[i + 1]
            if a.op == "call.rt" and c.op == "call.rt":
                if (rc_rt_name(a) == RC_RT_TEMP and rc_rt_name(c) == RC_RT_TEMP_TAKE and
                        rc_arg_count(a) == 1 and rc_arg_count(c) == 1 and
                        rc_single_arg(a) == rc_single_arg(c)):
                    ins.pop(i + 1)
                    ins.pop(i)
                    deleted += 1
                    if i > 0:
                        i -= 1
                    i += 1
                    continue
            i += 1
        bi += 1
    return deleted


# ── rc_mark_elide（rc_immortal_elide 尾部调用）─────────────────
# mark/cleanup 之间没有任何临时栈压/弹 -> 两条都是空操作（运行期 mark==temp_len 立即
# 返回）。全函数使用计数（mark 结果可能被别块 cleanup 用）；只认同块、唯一使用者
# 是本对 cleanup、区间内无 RcTemp/RcTempUnknown/RcTempTake 的形态。
def rc_mark_elide_function(f: IRFunc) -> int:
    nv: int = ir_func_vreg_count(f)
    if nv == 0:
        return 0
    uses: list[int] = []
    i: int = 0
    while i < nv:
        uses.append(0)
        i += 1
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            k: int = 0
            while k < len(insts[ii].uses):
                v: int = insts[ii].uses[k]
                if v >= 0 and v < nv:
                    uses[v] += 1
                k += 1
            ii += 1
        bi += 1
    deleted: int = 0
    bi = 0
    while bi < len(f.blocks):
        ins: list[IRInst] = f.blocks[bi].insts
        if len(ins) < 3:
            bi += 1
            continue
        i = 0
        while i + 2 < len(ins):
            a: IRInst = ins[i]
            if (a.op == "call.rt" and rc_rt_name(a) == RC_RT_MARK and a.dst >= 0 and
                    a.dst < nv and uses[a.dst] == 1):
                j: int = i + 1
                ok: bool = True
                while j < len(ins):
                    c: IRInst = ins[j]
                    if c.op == "call.rt":
                        nm: str = rc_rt_name(c)
                        if nm == RC_RT_CLEANUP:
                            if rc_arg_count(c) == 1 and rc_single_arg(c) == a.dst:
                                ins.pop(j)
                                ins.pop(i)
                                deleted += 1
                                if i > 0:
                                    i -= 1
                            else:
                                ok = False
                            break
                        if (nm == RC_RT_TEMP or nm == RC_RT_TEMP_UNKNOWN or
                                nm == RC_RT_TEMP_TAKE):
                            ok = False
                            break
                    j += 1
                if ok and j < len(ins):
                    i += 1
                    continue
            i += 1
        bi += 1
    return deleted


# ── rc_immortal_elide（C++ #30）──────────────────────────────────────
# 返回删除的 RC 调用条数（含末尾 rc_mark_elide 的 mark/cleanup 对）。
def rc_immortal_elide_function(m: IRModule, f: IRFunc) -> int:
    nb: int = len(f.blocks)
    nv: int = ir_func_vreg_count(f)
    ns: int = len(f.slot_tys)
    if nb == 0 or nv == 0:
        return 0
    # C++ 同门禁：带 handler 的函数直接放弃（is_generator/alt_entry_block 见文件头 3）。
    if ir_func_has_handlers(f) == 1:
        return 0
    # 门禁与「有 RC 调用」快速扫描（C++ 同一遍）。
    any_rc: bool = False
    bi: int = 0
    while bi < nb:
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            if insts[ii].op == "setjmp" or insts[ii].op == "eh.landing.pad":
                return 0
            if insts[ii].op == "call.rt":
                if ir_op_in(RC_ANY_RT, rc_rt_name(insts[ii])) == 1:
                    any_rc = True
            ii += 1
        bi += 1
    if not any_rc:
        return 0
    # 候选槽：堆类型、非形参、非 env 槽（lower 的 env 槽类型恒 unknown，heap=0 已排除）、
    # 不取址。
    cand: list[int] = []
    s: int = 0
    while s < ns:
        cand.append(rc_ty_heap(f.slot_tys[s]))
        s += 1
    pi: int = 0
    while pi < len(f.params):
        sl: int = f.params[pi].slot
        if sl >= 0 and sl < ns:
            cand[sl] = 0
        pi += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            if insts[ii].op == "slot.addr":
                sl = bce_slot_index(insts[ii])
                if sl >= 0 and sl < ns:
                    cand[sl] = 0
            ii += 1
        bi += 1
    # 静态惰性 vreg（与程序点无关）：单字节 ASCII str 字面量 / int 0 / str[str] 下标结果。
    vt: list[str] = bce_vreg_tys(f)
    stat: list[int] = []
    i = 0
    while i < nv:
        stat.append(0)
        i += 1
    bi = 0
    while bi < nb:
        insts = f.blocks[bi].insts
        ii = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.dst >= 0 and ins.dst < nv:
                if ins.op == "const.str":
                    stat[ins.dst] = rc_char_tab_const(m, rc_str_index(ins))
                elif ins.op == "const.int":
                    if ir_parse_int_text(ins.args, "rc const.int") == 0:
                        stat[ins.dst] = 1
                    else:
                        stat[ins.dst] = 0
                elif ins.op == "index.get":
                    rt: str = vt[ins.dst]
                    ot: str = ""
                    if len(ins.uses) == 2 and ins.uses[0] < nv:
                        ot = vt[ins.uses[0]]
                    if rt == "str" and ot == "str":
                        stat[ins.dst] = 1
                    else:
                        stat[ins.dst] = 0
            ii += 1
        bi += 1
    # Mov 常量传播到不动点（stat 只增）。
    ch: bool = True
    while ch:
        ch = False
        bi = 0
        while bi < nb:
            insts = f.blocks[bi].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "mov" and ins.dst >= 0 and ins.dst < nv and stat[ins.dst] == 0:
                    if rc_arg_count(ins) == 1:
                        a: int = ins.uses[0]
                        if a >= 0 and a < nv and stat[a] == 1:
                            stat[ins.dst] = 1
                            ch = True
                ii += 1
            bi += 1
    # CFG 后继（与 C++ rc.cpp 的 succ 同口径；pa canonical op 子集下等价 ir_func_succs）。
    succ: list[list[int]] = ir_func_succs(f)
    # 槽 must 数据流：in = 所有前驱 out 的交集；入口块固定 cand（堆槽初始 0）。
    bin: list[list[int]] = []
    bout: list[list[int]] = []
    b: int = 0
    while b < nb:
        bin.append([])
        bout.append([])
        s = 0
        while s < ns:
            bin[b].append(cand[s])
            bout[b].append(cand[s])
            s += 1
        b += 1
    rnd: int = 0
    while 1:
        if rnd > nb * 2 + 8:
            return 0
        changed: bool = False
        b = 0
        while b < nb:
            cur: list[int] = []
            s = 0
            while s < ns:
                cur.append(bin[b][s])
                s += 1
            insts = f.blocks[b].insts
            ii = 0
            while ii < len(insts):
                ins = insts[ii]
                if ins.op == "store.slot":
                    sl = bce_slot_index(ins)
                    if sl >= 0 and sl < ns:
                        inert: int = 0
                        if rc_arg_count(ins) == 1:
                            a = ins.uses[0]
                            if a >= 0 and a < nv and stat[a] == 1:
                                inert = 1
                        cur[sl] = inert
                    ii += 1
                    continue
                if ins.op == "call.rt":
                    rc_invalidate_write(ins, cur)
                ii += 1
            s = 0
            while s < ns:
                if cur[s] != bout[b][s]:
                    bout[b][s] = cur[s]
                    changed = True
                s += 1
            k: int = 0
            while k < len(succ[b]):
                t: int = succ[b][k]
                if t > 0 and t < nb:
                    s = 0
                    while s < ns:
                        if bin[t][s] == 1 and bout[b][s] == 0:
                            bin[t][s] = 0
                            changed = True
                        s += 1
                k += 1
            b += 1
        if not changed:
            break
        rnd += 1
    # 重写：按收敛后的块入口状态重走一遍，删掉惰性值上的 RC 调用。
    deleted: int = 0
    vinert: list[int] = []
    i = 0
    while i < nv:
        vinert.append(0)
        i += 1
    b = 0
    while b < nb:
        cur = []
        s = 0
        while s < ns:
            cur.append(bin[b][s])
            s += 1
        ilist: list[IRInst] = f.blocks[b].insts
        ii = 0
        while ii < len(ilist):
            x: IRInst = ilist[ii]
            if x.dst >= 0 and x.dst < nv:
                if x.op == "load.slot":
                    sl = bce_slot_index(x)
                    if sl >= 0 and sl < ns:
                        vinert[x.dst] = cur[sl]
                    else:
                        vinert[x.dst] = 0
                else:
                    vinert[x.dst] = stat[x.dst]
            if x.op == "store.slot":
                sl = bce_slot_index(x)
                if sl >= 0 and sl < ns:
                    if rc_arg_count(x) == 1:
                        a = x.uses[0]
                        if a >= 0 and a < nv and vinert[a] == 1:
                            cur[sl] = 1
                        else:
                            cur[sl] = 0
                    else:
                        cur[sl] = 0
                    ii += 1
                    continue
            if x.op == "call.rt":
                rc_invalidate_write(x, cur)
            if x.op == "call.rt" and rc_arg_count(x) == 1:
                if ir_op_in(RC_ANY_RT, rc_rt_name(x)) == 1:
                    v: int = x.uses[0]
                    if v >= 0 and v < nv and vinert[v] == 1:
                        ilist.pop(ii)
                        deleted += 1
                        continue
            ii += 1
        b += 1
    # RC temp 删干净后 mark/cleanup 对可能成为空操作（C++ 同为尾部调用）。
    deleted += rc_mark_elide_function(f)
    return deleted


# ── pass 入口（ir_run_pass dispatch）────────────────────────────────
# rc_unknown_specialize（C++ #29）：CallRt RcDecUnknown 的唯一实参 vreg 静态类型
# ir_is_heap 为真时把调用改成 RcDec（C++ 只改 Inst::imm，args 不动；文本面 = 换符号名）。
# 与 inline.cpp 里同类重写同口径（那边按 unk_ty 判，这里按 vreg 类型）。
def rc_unknown_specialize_function(f: IRFunc) -> int:
    nv: int = ir_func_vreg_count(f)
    vt: list[str] = bce_vreg_tys(f)
    changed: int = 0
    bi: int = 0
    while bi < len(f.blocks):
        insts: list[IRInst] = f.blocks[bi].insts
        ii: int = 0
        while ii < len(insts):
            ins: IRInst = insts[ii]
            if ins.op == "call.rt" and rc_arg_count(ins) == 1:
                if rc_rt_name(ins) == RC_RT_DEC_UNKNOWN:
                    v: int = ins.uses[0]
                    if v >= 0 and v < nv and rc_ty_heap(vt[v]) == 1:
                        ir_inst_set(ins, ins.dst, ins.dash, "call.rt",
                                    RC_RT_DEC + "(%" + str(v) + ")")
                        changed += 1
            ii += 1
        bi += 1
    return changed


def opt_pass_rc_unknown_specialize(m: IRModule) -> list[int]:
    specialized: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_unknown_specialize_function(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        specialized += n
        fi += 1
    m.stats.rc_unk[0] += specialized
    m.stats.rc_unk[3] += changed_funcs
    return [specialized, 0, 0, changed_funcs]


# A list still owns the tuple during a straight-line projection. Do not
# keep another reference in a dead local across loop iterations. Reject
# any other observer, including a captured/addressed slot or a second def.
def rc_tuple_projections(f: IRFunc, bi: int, pos: int) -> int:
    ins: list[IRInst] = f.blocks[bi].insts
    get: IRInst = ins[pos]
    if len(get.uses) != 2 or get.dst < 0 or get.typ[0:6] != "tuple[" or get.typ[len(get.typ)-1:] != "]":
        return 0
    for element in type_split_args(get.typ[6:len(get.typ)-1]):
        if element != "int":
            return 0
    # The base must be a list slot, not an unknown container or a temporary.
    if pos < 2 or ins[pos-2].op != "load.slot" or ins[pos-2].dst != get.uses[0]:
        return 0
    if ins[pos-2].typ != "list[" + get.typ + "]" or ins[pos-1].op != "load.slot" or ins[pos-1].dst != get.uses[1]:
        return 0
    if ins[pos+1].op != "call.rt" or rc_rt_name(ins[pos+1]) != "pa_rc_inc" or rc_single_arg(ins[pos+1]) != get.dst:
        return 0
    old: IRInst = ins[pos+2]
    put: IRInst = ins[pos+3]
    if old.op != "load.slot" or put.op != "store.slot" or rc_single_arg(put) != get.dst:
        return 0
    if ins[pos+4].op != "call.rt" or rc_rt_name(ins[pos+4]) != RC_RT_DEC or rc_single_arg(ins[pos+4]) != old.dst:
        return 0
    slot: int = bce_slot_index(put)
    if slot < 0 or slot >= len(f.slot_tys) or f.slot_tys[slot] != get.typ or bce_slot_index(old) != slot:
        return 0
    for param in f.params:
        if param.slot == slot:
            return 0
    if f.closure_flag != 0 or ir_func_has_handlers(f) == 1:
        return 0
    # Only consecutive scalar projections can use the borrowed reference.
    end: int = pos + 5
    while end + 1 < len(ins):
        load: IRInst = ins[end]
        read: IRInst = ins[end+1]
        if load.op != "load.slot" or bce_slot_index(load) != slot:
            break
        if read.op != "index.get.unchecked" or read.typ != "int" or len(read.uses) != 2 or read.uses[0] != load.dst:
            return 0
        end += 2
    if end == pos + 5:
        return 0
    ud: IRUseDef = ir_func_use_def(f)
    if ud.uses[get.dst] != 2 or old.dst < 0 or ud.uses[old.dst] != 1:
        return 0
    for step in range(pos+5, end, 2):
        if ins[step].dst < 0 or ud.uses[ins[step].dst] != 1:
            return 0
    # After the projection, only the normal release-and-zero epilogue
    # may refer to the slot. Leave it intact: the slot stays initially null.
    for block_id in range(len(f.blocks)):
        rows: list[IRInst] = f.blocks[block_id].insts
        i: int = 0
        while i < len(rows):
            op: IRInst = rows[i]
            if op.op == "slot.addr" or op.rw_slot == slot or op.op == "eh.begin":
                return 0
            if block_id == bi and i >= pos and i < end:
                i = end
                continue
            if (op.op == "store.slot" or op.op == "load.slot") and bce_slot_index(op) == slot:
                if op.op != "load.slot" or i + 2 >= len(rows) or op.dst < 0 or ud.uses[op.dst] != 1:
                    return 0
                if rows[i+1].op != "call.rt" or rc_rt_name(rows[i+1]) != RC_RT_DEC or rc_single_arg(rows[i+1]) != op.dst:
                    return 0
                zero: IRInst = rows[i+2]
                if zero.op != "store.slot" or bce_slot_index(zero) != slot:
                    return 0
                z: int = rc_single_arg(zero)
                if z < 0 or ud.def_blk[z] < 0:
                    return 0
                init: IRInst = f.blocks[ud.def_blk[z]].insts[ud.def_pos[z]]
                if init.op != "const.int" or init.args != "0":
                    return 0
                i += 2
            i += 1
    tail: list[IRInst] = []
    for k in range(pos+6, end, 2):
        lptr_set_base(ins[k], get.dst)
        tail.append(ins[k])
    rest: list[IRInst] = ins[end:]
    del ins[pos+1:]
    for projection in tail:
        ins.append(projection)
    for later in rest:
        ins.append(later)
    return 1


def rc_borrow_tuple_locals(f: IRFunc) -> int:
    candidate: bool = False
    for ty in f.slot_tys:
        if ty[0:6] == "tuple[":
            candidate = True
            break
    if not candidate:
        return 0
    count: int = 0
    for bi in range(len(f.blocks)):
        ins: list[IRInst] = f.blocks[bi].insts
        i: int = 0
        while i + 6 < len(ins):
            if ins[i].op == "index.get" and ins[i].typ[0:6] == "tuple[":
                count += rc_tuple_projections(f, bi, i)
            i += 1
    return count


def opt_pass_rc_redundant_pairs(m: IRModule) -> list[int]:
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_redundant_pairs_function(m.funcs[fi])
        n += rc_borrow_tuple_locals(m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        deleted += n
        fi += 1
    m.stats.rc_pair[0] += deleted
    m.stats.rc_pair[1] += deleted // 2
    m.stats.rc_pair[3] += changed_funcs
    return [deleted, 0, 0, changed_funcs]


def opt_pass_rc_immortal_elide(m: IRModule) -> list[int]:
    deleted: int = 0
    changed_funcs: int = 0
    fi: int = 0
    while fi < len(m.funcs):
        n: int = rc_immortal_elide_function(m, m.funcs[fi])
        if n > 0:
            changed_funcs += 1
        deleted += n
        fi += 1
    m.stats.rc_imm[0] += deleted
    m.stats.rc_imm[3] += changed_funcs
    return [deleted, 0, 0, changed_funcs]


# 文本级入口（harness / plain Python 参考实现复用；一次 parse -> pass -> emit）。
def opt_rc_redundant_pairs_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_redundant_pairs(m)
    return ir_emit_text(m)


def opt_rc_immortal_elide_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_immortal_elide(m)
    return ir_emit_text(m)


# 文本级入口（rc_unknown_specialize 单 pass oracle / 受控链复用）。
def opt_rc_unknown_specialize_text(text: str) -> str:
    m: IRModule = ir_parse_text(text)
    opt_pass_rc_unknown_specialize(m)
    return ir_emit_text(m)


# --opt-report 摘要。
def opt_rc_pair_report(stats: OptStats) -> str:
    return ("opt=rc_redundant_pairs deleted=" + str(stats.rc_pair[0]) +
            " pairs=" + str(stats.rc_pair[1]) + " changed_funcs=" +
            str(stats.rc_pair[3]))


def opt_rc_immortal_report(stats: OptStats) -> str:
    return ("opt=rc_immortal_elide deleted=" + str(stats.rc_imm[0]) +
            " changed_funcs=" + str(stats.rc_imm[3]) + " is_bytes=meta")


def opt_rc_unknown_report(stats: OptStats) -> str:
    return ("opt=rc_unknown_specialize specialized=" + str(stats.rc_unk[0]) +
            " changed_funcs=" + str(stats.rc_unk[3]))
