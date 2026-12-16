# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_data.py —— 字符串转义、常量与类元数据（R75 从 asm_func 段尾切出）。
# 顺序契约：asm_func.py → asm_data.py → asm.py（保持原顺序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

# ── R80 P3：any 动态算子的复用提示（stage0 backend/tag.cpp any_reuse_ok）──
# 结果 dst 在**同块**被存回 S，且某实参恰是同块对 S 的装载、单使用、装载到
# 存储之间没有对 S 的其它写入 → 该实参是「即将被覆盖的槽值」，可作原位复用
# 提示（运行时再验 tag==FBOX && rc==1）。-O0 恒 0；生成器同样适用（stage0
# 只看块/位置，不看 is_generator）。
def any_reuse_arg(st: EmitState, f: Func, ins: Inst) -> int:
    if f.plan.opt2 != 1:
        return 0
    bi: int = st.cur_block
    if bi < 0 or bi >= len(f.blocks):
        return 0
    bl: list[Inst] = f.blocks[bi].insts
    store_pos: int = -1
    store_idx: int = -1
    store_global: int = 0
    j: int = st.cur_pos + 1
    while j < len(bl):
        nx: Inst = bl[j]
        if (nx.op == "store.slot" or nx.op == "store.global") and len(nx.uses) > 0:
            if nx.uses[0] == ins.dst:
                store_pos = j
                if nx.op == "store.slot":
                    store_idx = nx.sidx
                else:
                    store_idx = nx.gidx
                    store_global = 1
                j = len(bl)
                break
        if (nx.op == "jump" or nx.op == "branch" or nx.op == "return" or
                nx.op == "gen.yield" or nx.op == "gen.await" or nx.op == "gen.done"):
            j = len(bl)
            break
        j += 1
    if store_pos < 0:
        return 0
    v1: int = -1
    v2: int = -1
    if ins.rt == "pa_any_arith":
        if len(ins.uses) > 2:
            v1 = ins.uses[1]
            v2 = ins.uses[2]
    elif len(ins.uses) > 0:
        v1 = ins.uses[0]
    if v1 >= 0 and v1 < f.nv and f.use_count[v1] == 1 and reuse_match(st, f, bl, v1, store_pos, store_idx, store_global) == 1:
        return 1
    if v2 >= 0 and v2 < f.nv and f.use_count[v2] == 1 and reuse_match(st, f, bl, v2, store_pos, store_idx, store_global) == 1:
        return 1
    return 0

def reuse_match(st: EmitState, f: Func, bl: list[Inst], v: int, store_pos: int, store_idx: int, store_global: int) -> int:
    dp: int = st.cur_pos - 1
    while dp >= 0:
        if bl[dp].dst == v:
            break
        dp -= 1
    if dp < 0:
        return 0
    defi: Inst = bl[dp]
    ok: int = 0
    if store_global == 1:
        if defi.op == "load.global" and defi.gidx == store_idx:
            ok = 1
    elif defi.op == "load.slot" and defi.sidx == store_idx:
        ok = 1
    if ok == 0:
        return 0
    k: int = dp + 1
    while k < store_pos:
        mx: Inst = bl[k]
        if mx.op == "store.slot" or mx.op == "store.global":
            mi: int = mx.sidx
            if mx.op == "store.global":
                mi = mx.gidx
            if mi == store_idx:
                return 0
        k += 1
    return 1

def asm_escape(s: str) -> str:
    r: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c == "\\":
            r += "\\\\"
        elif c == "\"":
            r += "\\\""
        elif c == "\n":
            r += "\\n"
        elif c == "\t":
            r += "\\t"
        else:
            r += c
        i += 1
    return r

def mul64(a: int, b: int) -> int:
    # The low four base-2^16 digits suffice. Each partial sum fits signed i64.
    a0: int = a & 65535
    a1: int = (a >> 16) & 65535
    a2: int = (a >> 32) & 65535
    a3: int = (a >> 48) & 65535
    b0: int = b & 65535
    b1: int = (b >> 16) & 65535
    b2: int = (b >> 32) & 65535
    b3: int = (b >> 48) & 65535
    p0: int = a0 * b0
    p1: int = (p0 >> 16) + a1 * b0 + a0 * b1
    p2: int = (p1 >> 16) + a2 * b0 + a1 * b1 + a0 * b2
    p3: int = (p2 >> 16) + a3 * b0 + a2 * b1 + a1 * b2 + a0 * b3
    return (p0 & 65535) | ((p1 & 65535) << 16) | ((p2 & 65535) << 32) | ((p3 & 65535) << 48)


def lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def str_hash(s: str) -> int:
    h: int = 1469598103934665603
    data: bytes = s.encode()
    i: int = 0
    while i < len(data):
        c: int = data[i]
        h = h ^ c
        h = mul64(h, 1099511628211)
        i += 1
    h = h ^ lshr(h, 30)
    h = mul64(h, -4658895280553007687)
    h = h ^ lshr(h, 27)
    h = mul64(h, -7723592293110705685)
    h = h ^ lshr(h, 31)
    if h == 0:
        h = 1
    return h

def u_utf8(s: str) -> list[int]:
    # R62 T-COV B05：按**字节**取串（s.encode()）：正常 UTF-8 串与 bytes 字面量的
    # 非 UTF-8 原始字节都得到精确字节内容；stage0 侧常量池/哈希全是 std::string
    # 字节口径（含 len/asm_escape/str_literal_hash）。
    out: list[int] = []
    bv: bytes = s.encode()
    i: int = 0
    while i < len(bv):
        out.append(bv[i])
        i += 1
    return out

def asm_escape_bytes(s: str) -> str:
    data: bytes = s.encode()
    out: str = ""
    i: int = 0
    while i < len(data):
        c: int = data[i]
        if c == 34:
            out += chr(92) + chr(34)
        elif c == 92:
            out += chr(92) + chr(92)
        elif c == 10:
            out += chr(92) + "n"
        elif c == 9:
            out += chr(92) + "t"
        elif c == 13:
            out += chr(92) + "r"
        elif c < 32 or c >= 127:
            out += chr(92) + octal3(c)
        else:
            out += chr(c)
        i += 1
    return out

def octal3(c: int) -> str:
    out: str = ""
    x: int = c
    i: int = 0
    while i < 3:
        out = chr(48 + (x & 7)) + out
        x = x >> 3
        i += 1
    return out

def hex64(v: int) -> str:
    digits: str = "0123456789abcdef"
    out: str = ""
    x: int = v
    i: int = 0
    while i < 16:
        d: int = x & 15
        out = digits[d] + out
        x = lshr(x, 4)
        i += 1
    j: int = 0
    while j < 15 and out[j] == "0":
        j += 1
    return "0x" + out[j:]

def hexpad16(v: int) -> str:
    digits: str = "0123456789abcdef"
    x: int = v
    out: str = ""
    i: int = 0
    while i < 16:
        out = digits[x & 15] + out
        x = lshr(x, 4)
        i += 1
    return out

def q(s: str) -> str:
    return "\t.quad " + s

# ── R34 classself：类元数据（vtable / named slots / named fields / 稳定类 id）──
def u_mul64_asm(a: int, b: int) -> int:
    # pa 的 int 是 i64：64 位无符号乘用 16 位分肢做，避免有符号溢出。
    al: list[int] = [a & 0xFFFF, (a >> 16) & 0xFFFF, (a >> 32) & 0xFFFF, (a >> 48) & 0xFFFF]
    bl: list[int] = [b & 0xFFFF, (b >> 16) & 0xFFFF, (b >> 32) & 0xFFFF, (b >> 48) & 0xFFFF]
    r: list[int] = [0, 0, 0, 0]
    i: int = 0
    while i < 4:
        j: int = 0
        while j + i < 4:
            r[i + j] += al[i] * bl[j]
            j += 1
        i += 1
    carry: int = 0
    i = 0
    while i < 4:
        v: int = r[i] + carry
        r[i] = v & 0xFFFF
        carry = v >> 16
        i += 1
    return r[0] | (r[1] << 16) | (r[2] << 32) | (r[3] << 48)

def fnv1a64_str(s: str) -> int:
    # src/ir/module_symbols.cpp 的 fnv1a64：offset basis 1469598103934665603。
    data: list[int] = u_utf8(s)
    h: int = 1469598103934665603
    i: int = 0
    while i < len(data):
        h = u_mul64_asm(h ^ data[i], 1099511628211)
        i += 1
    return h

def emit_u64_to_f64(st: EmitState, src: str) -> None:
    # cvtsi2sdq 按有符号数解释；对高半区先保留舍入粘滞位再折半。
    small: str = fresh_label(st, "u2dsm")
    done: str = fresh_label(st, "u2dend")
    emit2(st, "movq", src, "%rax")
    emit2(st, "testq", "%rax", "%rax")
    emit1(st, "js", small)
    emit2(st, "cvtsi2sdq", "%rax", "%xmm0")
    emit1(st, "jmp", done)
    emit(st, small + ":")
    emit2(st, "movq", "%rax", "%rcx")
    emit_imm_i(st, "shrq", 1, "%rax")
    emit_imm_i(st, "andq", 1, "%rcx")
    emit2(st, "orq", "%rcx", "%rax")
    emit2(st, "cvtsi2sdq", "%rax", "%xmm0")
    emit2(st, "addsd", "%xmm0", "%xmm0")
    emit(st, done + ":")


GENERIC_RTS.append("pa_re_findall_groups_str")
GENERIC_RTS.append("pa_attr_dict_view")
GENERIC_RTS += ["pa_asyncgen_anext", "pa_asyncgen_asend",
                "pa_asyncgen_athrow", "pa_asyncgen_aclose"]

# R80：动态名字表的低位字段偏移与高字节类型，见 rt_dyn.c。
GENERIC_RTS += ["pa_attr_get", "pa_attr_set", "pa_attr_has",
                "pa_future_set_result", "pa_future_set_exception",
                "pa_future_set_exception_value", "pa_future_add_callback",
                "pa_future_result", "pa_future_exception",
                "pa_asyncio_task_result", "pa_asyncio_task_exception"]
GENERIC_RTS.append("pa_raise_own")
GENERIC_RTS += ["pa_dyn_attr_get", "pa_dyn_attr_get_f", "pa_dyn_get_attr_or",
                "pa_dyn_get_attr_need", "pa_dyn_has_attr", "pa_dyn_set_attr",
                "pa_dyn_resolve_site", "pa_dyn_call_kw"]


def dyn_field_entry(off: int, ty: str) -> int:
    if ty == "int":
        return off | (1 << 56)
    if ty == "float":
        return off | (2 << 56)
    if ty == "bool":
        return off | (3 << 56)
    return off


def dyn_named_method(m: Module, ci: int, name: str, fn: Func, fl: int) -> list[int]:
    # class_info 的 call_sig 排除接收者；参数个数不能由 ABI 参数总数代替。
    cl: ClassLayout = m.layouts[ci]
    j: int = idx_in_list(name, cl.methods)
    if j < 0:
        fail("missing dynamic method declaration: " + name)
    sig: list[int] = cl.method_meta[j]
    n: int = sig[0]
    minimum: int = n
    if sig[1] != 0:
        fl = fl | 8
    if sig[2] != 0:
        fl = fl | 4
    if sig[3] != 0:
        fl = fl | 16
    if cl.factory[j] == 1:
        fl = fl | (2 << 6)
    i: int = 0
    while i < n:
        if sig[4 + i] != 0:
            minimum -= 1
        if i < 5 and is_fp_ty(fn.params[i + 1].ty) == 1:
            fl = fl | (1 << (8 + i))
        i += 1
    return [minimum, n, fl]


def emit_dict_release(m: Module, st: EmitState, ci: int, symbol: str) -> None:
    if m.cls_dict_off[ci] == 0:
        return
    emit2(st, "movq", str(m.cls_dict_off[ci]) + "(%rbx)", "%rdi")
    emit2(st, "testq", "%rdi", "%rdi")
    emit1(st, "je", "1f")
    emit1(st, "call", symbol)
    emit(st, "1:")


def ir_method_name(irname: str, cname: str) -> str:
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        fail("method func not owned by class " + cname + ": " + irname)
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        fail("bad method func name: " + irname)
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            fail("bad method func suffix: " + irname)
        i += 1
    return rest[:r]

def ir_method_name_opt(irname: str, cname: str) -> str:
    # R55 cover2：ir_method_name 的非致命版本——函数名不属于 cname 时返回 ""
    #（继承来的 vtable 槽指向基类实现，不是本类方法）。
    pre: str = cname + "_"
    if len(irname) <= len(pre) or irname[0:len(pre)] != pre:
        return ""
    rest: str = irname[len(pre):]
    r: int = rest.rfind("_")
    if r <= 0 or r + 1 >= len(rest):
        return ""
    i: int = r + 1
    while i < len(rest):
        c: str = rest[i]
        if c < "0" or c > "9":
            return ""
        i += 1
    return rest[:r]

def ir_name_owned_by_ancestor(m: Module, irname: str, cid: int) -> int:
    # 继承 vtable 槽里的实现必须属于某个祖先类（R68：多继承按 MRO 表检查）。
    if cid < 0 or cid >= len(m.layouts):
        return 0
    ms: list[int] = m.layouts[cid].mro
    if len(ms) > 1:
        k: int = 1
        while k < len(ms):
            if ir_method_name_opt(irname, m.layouts[ms[k]].name) != "":
                return 1
            k += 1
        return 0
    k = m.layouts[cid].base_cid
    while k >= 0:
        if ir_method_name_opt(irname, m.layouts[k].name) != "":
            return 1
        k = m.layouts[k].base_cid
    return 0

def ty_norm_asm(t: str) -> str:
    # 去掉注解文本里的空白（dict[str, str] 与 dict[str,str] 同口径）。
    out: str = ""
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c != " " and c != "\t":
            out += c
        i += 1
    return out

def field_heap_of(m: Module, t: str) -> int:
    # 字段类型 → 析构与 GC 的所有权位；仅对已知布局发射。
    tt: str = ty_norm_asm(ty_strip_optional(t))  # R63 B02：Optional[T] 按 T 定堆位
    if tt == "int" or tt == "bool" or tt == "float" or is_fixed_ty_a(tt) == 1:
        # R39：float 字段在 -O0 里就是 8 字节原始字（field.get/set 都 movq，
        # double 位模式直接搬），dtor/gcrel 口径与 int 相同（非堆）。
        return 0
    if tt == "str":
        return 1
    # R74 模块链：bytes/file 字段是 RC 堆指针（io.BytesIO.data / 文件对象字段；
    # dtor/gcrel 口径与 str 同）。
    if tt[0:5] == "func(" or tt[0:7] == "buffer[" or tt == "bytes" or tt == "file" or generator_elem_ty(tt) != "":
        return 1
    if tt == "big":
        # R39 G10：big 字段是 8 字节 RC 堆指针（dtor/gcrel 口径与 str 同）。
        return 1
    if tt[0:4] == "set[" or tt[0:5] == "list[" or tt[0:5] == "dict[" or tt[0:5] == "type[" or tt[0:6] == "tuple[":
        return 1
    # R61 B01：unknown 域字段（object/Any 注解，或 None join 的隐式字段）：
    # stage0 field_heap=2 —— 析构/GC 释放都走注册表 pa_rc_dec_unknown。
    if tt == "unknown":
        return 2
    # Imported aliases are accepted in declarations, not in slot names.
    if target_has_class(m.types, tt) == 1 or tt in m.types.aliases:
        return 1
    fail("class field type not modeled: " + t)
    return 0

# ── R57 T-COV async：gen.* 指令发射（stage0 backend/ops.cpp Gen* 分支）────────
def gen_gen_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::GenNew：n_slots / resume / gcrel / frame_kind 四实参。
    gi: int = ins.ival
    if gi < 0 or gi >= len(m.gen_n_slots):
        fail("gen.new: generator metadata missing (canonical lower side channel required)")
    emit2(st, "movq", "$" + str(m.gen_n_slots[gi]), ARG_REGS[0])
    emit2(st, "leaq", entry_ref(m.plan, m.gen_resume[gi]) + "(%rip)", ARG_REGS[1])
    emit2(st, "leaq", ".Lgengcrel" + str(gi) + "(%rip)", ARG_REGS[2])
    emit2(st, "movq", "$" + str(m.gen_fk[gi]), ARG_REGS[3])
    emit1(st, "call", "pa_gen_new")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_set(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::GenSetSlot：基址 %rax + 值暂存 %rcx -> 8*(10+slot)。
    emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    emit2(st, "movq", src_mop(f, st, ins.uses[1]), "%rcx")
    emit2(st, "movq", "%rcx", str(8 * (10 + ins.sidx)) + "(%rax)")

def gen_gen_frame_field(st: EmitState, m: Module, f: Func, ins: Inst, off: int) -> None:
    emit2(st, "movq", str(off) + "(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_take_exc(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "64(%r15)", "%rax")
    emit2(st, "movq", "$0", "64(%r15)")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_sent(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "16(%r15)", "%rax")
    move_to(st, dst_mop(f, st, ins.dst), "%rax")

def gen_gen_suspend(st: EmitState, m: Module, f: Func, ins: Inst, is_await: int) -> None:
    # backend/ops.cpp GenYield/GenAwait：值 -> 24(%r15)，state -> 0(%r15)，
    # 返回 0 前走尾声；await 额外置 status=3（运行时区分 yield/await）。
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
    else:
        emit2(st, "xorl", "%eax", "%eax")
    emit2(st, "movq", "%rax", "24(%r15)")
    emit2(st, "movq", "$" + str(ins.ival), "0(%r15)")
    if is_await == 1:
        emit2(st, "movq", "$3", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def gen_gen_rethrow(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    emit2(st, "movq", "%r15", ARG_REGS[0])
    emit1(st, "call", "pa_coro_rethrow")
    emit(st, "\tud2")

def gen_gen_done(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    if len(ins.uses) > 0 and ins.uses[0] >= 0:
        emit2(st, "movq", src_mop(f, st, ins.uses[0]), "%rax")
        emit2(st, "movq", "%rax", "24(%r15)")
        if f.plan.legacy_canonical == 0 and f.vtypes[ins.uses[0]] != "None":
            # Terminal frames no longer dispatch. Mark an explicit result,
            # including integer zero, independently of the output word.
            emit2(st, "movq", "$-1", "0(%r15)")
    emit2(st, "movq", "$1", "8(%r15)")
    emit2(st, "xorl", "%eax", "%eax")
    emit_epilogue(st, f)

def apply_gen_meta(m: Module) -> None:
    # gen_flags：每函数 1 = resume（gen 帧 ABI）。
    i: int = 0
    while i < len(m.gen_flags):
        if i < len(m.funcs) and m.gen_flags[i] == 1:
            m.funcs[i].is_gen = 1
        elif i < len(m.funcs) and m.gen_flags[i] == 2:
            m.funcs[i].is_gen_wrapper = 1
        i += 1
    # gen_meta："<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."。
    i = 0
    while i < len(m.gen_meta):
        parts: list[str] = m.gen_meta[i].split("|")
        if len(parts) != 4:
            fail("bad gen meta row: " + m.gen_meta[i])
        m.gen_n_slots.append(int(parts[0]))
        m.gen_resume.append(int(parts[1]))
        m.gen_fk.append(int(parts[2]))
        ks: list[int] = []
        if parts[3] != "":
            pairs: list[str] = parts[3].split(",")
            k: int = 0
            while k < len(pairs):
                pb: list[str] = pairs[k].split(":")
                ks.append(int(pb[0]))
                ks.append(int(pb[1]))
                k += 1
        m.gen_kinds.append(ks)
        i += 1

GENERIC_RTS += ["pa_vt_spawn", "pa_vt_join", "pa_vt_sleep", "pa_chan_new",
                "pa_chan_send", "pa_chan_recv", "pa_chan_send_f", "pa_chan_recv_f"]

# R78：固定参数的运行时入口；JSON 的 float 参数/返回值使用整数位模式。
GENERIC_RTS += ["pa_class_ctor", "pa_exc_info", "pa_json_loads", "pa_json_parse", "pa_json_op",
                "pa_json_dumps", "pa_json_dumps_any_flags", "pa_json_load",
                "pa_json_dump", "pa_json_dump_any"]

# ── R77 asm：C 互操作 call.extern 的 SysV x86_64 标量编组 ─────────────────
# IR 文本：`%d = call.extern <签名>_<C符号>(%a, ...)`。第一个下划线前是 ABI
# 紧凑签名：首字符=返回（i=int64 / d=int32 / f=double / s=str / v=None），
# 其余每个字符按序对应一个实参（i/d/f/s/b/l）。符号本身可含下划线。
# s/b 入参取 PyAdamasStr 的 data（+24），l 取 PyAdamasList 的 data（+16）；
# ptr 形参由 lower 按实参类型映射成 b/l 后再进来，asm 只认上述字符。
EXT_RET_CHARS: str = "idfsvBuSFxXhHWbPA"
EXT_ARG_CHARS: str = "idfsbluygFxXhHWSB"
EXT_IDENT_CHARS: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_$"
EXT_CB_PARAM_CHARS: str = "idufBbxXhHW"
EXT_CB_RET_CHARS: str = "idufvBbxXhHW"

CB_ARG64: list[str] = ARG_REGS
CB_ARG32: list[str] = ["%edi", "%esi", "%edx", "%ecx", "%r8d", "%r9d"]
CB_ARG16: list[str] = ["%di", "%si", "%dx", "%cx", "%r8w", "%r9w"]
CB_ARG8: list[str] = ["%dil", "%sil", "%dl", "%cl", "%r8b", "%r9b"]

def ext_cb_count(ch: str) -> int:
    return (ord(ch[1]) - 48) * 10 + (ord(ch[2]) - 48)

def ext_cb_ok(ch: str) -> int:
    # chunk 自校验：C + 两位个数 + 返回码 + 参数码，长度必须精确吻合。
    if len(ch) < 4:
        return 0
    d1: int = ord(ch[1]) - 48
    d2: int = ord(ch[2]) - 48
    if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
        return 0
    n: int = d1 * 10 + d2
    if len(ch) != 4 + n:
        return 0
    if EXT_CB_RET_CHARS.find(ch[3]) < 0:
        return 0
    j: int = 0
    while j < n:
        if EXT_CB_PARAM_CHARS.find(ch[4 + j]) < 0:
            return 0
        j += 1
    return 1

def ext_arg_chunks(body: str) -> list[str]:
    # 按实参切分 ABI 串；格式非法返回空表（调用方 ext_sig_bad 判失败）。
    out: list[str] = []
    i: int = 0
    while i < len(body):
        c: str = body[i]
        if c == "C":
            if i + 4 > len(body):
                return []
            d1: int = ord(body[i + 1]) - 48
            d2: int = ord(body[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                return []
            n: int = d1 * 10 + d2
            end: int = i + 4 + n
            if end > len(body):
                return []
            ch: str = body[i:end]
            if ext_cb_ok(ch) == 0:
                return []
            out.append(ch)
            i = end
        else:
            out.append(c)
            i += 1
    return out

def ext_split(rt: str) -> list[str]:
    # 首个下划线分界：前=签名、后=符号（符号可再含下划线）。
    u: int = rt.find("_")
    if u <= 0 or u + 1 >= len(rt):
        return ["", ""]
    return [rt[0:u], rt[u + 1:]]

def ext_sig_bad(sig: str, sym: str, nargs: int) -> int:
    # 签名/符号不合法一律拒绝（lower 侧 bug 不能静默发出错调用）。
    if sig == "" or sym == "" or (sym[0] >= "0" and sym[0] <= "9"):
        return 1
    k: int = 0
    while k < len(sym):
        if EXT_IDENT_CHARS.find(sym[k]) < 0:
            return 1
        k += 1
    toks: list[str] = ext_sig_tokens(sig)
    if len(toks) == 0:
        return 1
    if len(toks) - 1 != nargs:
        return 1
    if toks[0][0:1] == "A":
        if len(ext_struct_tok(toks[0])) != 2:
            return 1
    elif toks[0][0:1] == "C":
        if ext_cb_ok(toks[0]) == 0:
            return 1
    elif EXT_RET_CHARS.find(toks[0]) < 0:
        return 1
    k = 1
    while k < len(toks):
        if toks[k][0:1] == "A":
            if len(ext_struct_tok(toks[k])) != 2:
                return 1
        elif toks[k][0:1] == "C":
            if ext_cb_ok(toks[k]) == 0:
                return 1
        elif len(toks[k]) != 1 or EXT_ARG_CHARS.find(toks[k]) < 0:
            return 1
        k += 1
    return 0


def ext_struct_tok(tok: str) -> list[int]:
    # "A<size>.<mask>;" -> [size, mask]；非法返回空表（十进制，非十六进制，
    # 因为自举子集没有 int(x, 16)）。
    if len(tok) < 5 or tok[0] != "A":
        return []
    p: int = tok.find(".")
    e: int = tok.find(";")
    if p <= 1 or e <= p + 1:
        return []
    return [int(tok[1:p]), int(tok[p + 1:e])]


def ext_sig_tokens(sig: str) -> list[str]:
    # 签名 -> 返回/实参 token。标量单字符；按值结构体是 "A<size>.<mask>;"。
    toks: list[str] = []
    i: int = 0
    while i < len(sig):
        c: str = sig[i]
        if c == "V":
            i += 1
            continue
        if c == "C":
            if i + 3 >= len(sig):
                return []
            d1: int = ord(sig[i + 1]) - 48
            d2: int = ord(sig[i + 2]) - 48
            if d1 < 0 or d1 > 9 or d2 < 0 or d2 > 9:
                return []
            cn: int = d1 * 10 + d2
            ce: int = i + 4 + cn
            if ce > len(sig):
                return []
            ct: str = sig[i:ce]
            if ext_cb_ok(ct) == 0:
                return []
            toks.append(ct)
            i = ce
            continue
        if c == "A":
            j: int = i + 1
            while j < len(sig) and sig[j] >= "0" and sig[j] <= "9":
                j += 1
            if j < len(sig) and sig[j] == ".":
                k: int = j + 1
                while k < len(sig) and sig[k] >= "0" and sig[k] <= "9":
                    k += 1
                if k < len(sig) and sig[k] == ";":
                    toks.append(sig[i:k + 1])
                    i = k + 1
                    continue
            return []
        toks.append(c)
        i += 1
    return toks


def ext_place(sig: str) -> list[list[int]]:
    # SysV 落点规划（cffi.cpp gen_call_extern 同口径）：
    #   head = [ret_struct, ret_size, ret_mask, hidden, sp, tmp_need, fp_used]
    #   结构体实参 = [1, size, mask, stack_off, chunks, kind0, reg0, ...]
    #   标量实参   = [0, fp, reg, stack_off]
    # 结构体一次判定：>16B 或寄存器不够 -> 整块走栈（不消耗寄存器）。
    toks: list[str] = ext_sig_tokens(sig)
    if len(toks) == 0:
        return []
    ret_struct: int = 0
    ret_size: int = 0
    ret_mask: int = 0
    if toks[0][0:1] == "A":
        rv: list[int] = ext_struct_tok(toks[0])
        if len(rv) != 2:
            return []
        ret_struct = 1
        ret_size = rv[0]
        ret_mask = rv[1]
    hidden: int = 0
    if ret_struct == 1 and ret_size > 16:
        hidden = 1
    gi: int = 0
    if hidden == 1:
        gi = 1
    fi: int = 0
    sp: int = 0
    plan: list[list[int]] = []
    head: list[int] = [ret_struct, ret_size, ret_mask, hidden, 0, 0, 0]
    plan.append(head)
    ai: int = 1
    while ai < len(toks):
        tok: str = toks[ai]
        if tok[0:1] == "A":
            sv: list[int] = ext_struct_tok(tok)
            if len(sv) != 2:
                return []
            size: int = sv[0]
            mask: int = sv[1]
            chunks: int = (size + 7) // 8
            ni: int = 0
            nf: int = 0
            c: int = 0
            while c < chunks:
                if ((mask >> c) & 1) == 1:
                    nf += 1
                else:
                    ni += 1
                c += 1
            rec: list[int] = [1, size, mask, -1, chunks]
            if size > 16 or gi + ni > len(ARG_REGS) or fi + nf > SYSV_FP_ARGS:
                rec[3] = sp * 8
                sp += chunks
                c = 0
                while c < chunks:
                    rec.append(0)
                    rec.append(-1)
                    c += 1
            else:
                c = 0
                while c < chunks:
                    if ((mask >> c) & 1) == 1:
                        rec.append(1)
                        rec.append(fi)
                        fi += 1
                    else:
                        rec.append(0)
                        rec.append(gi)
                        gi += 1
                    c += 1
        else:
            fp: int = 0
            if tok == "f" or tok == "F":
                fp = 1
            rec = [0, fp, -1, -1]
            if fp == 1 and fi < SYSV_FP_ARGS:
                rec[2] = fi
                fi += 1
            elif fp == 0 and gi < len(ARG_REGS):
                rec[2] = gi
                gi += 1
            else:
                rec[3] = sp * 8
                sp += 1
        plan.append(rec)
        ai += 1
    head[4] = sp
    head[6] = fi
    if hidden == 1:
        head[5] = 8
    elif ret_struct == 1 and ret_size <= 16:
        head[5] = 32
    return plan


def ext_out_bytes(rt: str) -> int:
    # call.extern 出参区：栈实参 + 返回落地临时槽（stage0 的
    # outgoing_bytes 在结构体场景下要按真实栈槽数算）。
    r: list[str] = ext_split(rt)
    sig: str = r[0]
    if sig[0:1] == "Z":
        sig = sig[1:]
    plan: list[list[int]] = ext_place(sig)
    if len(plan) == 0:
        return 0
    return plan[0][4] * 8 + plan[0][5]


def ext_load_chunk(st: EmitState, base: str, off: int, bytes: int) -> None:
    # 不足 8 字节的尾部按实际宽度读（cffi.cpp load_chunk 同口径）。
    if bytes >= 8:
        emit2(st, "movq", str(off) + "(" + base + ")", "%r10")
    elif bytes >= 4:
        emit2(st, "movl", str(off) + "(" + base + ")", "%r10d")
    elif bytes >= 2:
        emit2(st, "movzwl", str(off) + "(" + base + ")", "%r10d")
    else:
        emit2(st, "movzbl", str(off) + "(" + base + ")", "%r10d")


def ext_store_chunk(st: EmitState, base: str, off: int, bytes: int) -> None:
    if bytes >= 8:
        emit2(st, "movq", "%r10", str(off) + "(" + base + ")")
    elif bytes >= 4:
        emit2(st, "movl", "%r10d", str(off) + "(" + base + ")")
    elif bytes >= 2:
        emit2(st, "movw", "%r10w", str(off) + "(" + base + ")")
    else:
        emit2(st, "movb", "%r10b", str(off) + "(" + base + ")")

def ext_arg_into(st: EmitState, f: Func, v: int, c: str, reg: str) -> None:
    # 把一个标量实参装进整型寄存器 reg。s/b/l 先取 payload（NULL 原样传，
    # 不解引用——与 backend/cffi.cpp 的 arg_into 同口径）。
    s: str = src_mop(f, st, v)
    off: int = -1
    if c == "s" or c == "S" or c == "y":
        off = 24
    elif c == "l":
        off = 16
    elif c == "g":
        off = 8
    if off >= 0:
        if s != "%r10":
            emit2(st, "movq", s, "%r10")
        lab: str = fresh_label(st, "cext")
        emit2(st, "testq", "%r10", "%r10")
        emit1(st, "je", lab)
        emit2(st, "movq", str(off) + "(%r10)", "%r10")
        emit(st, lab + ":")
        s = "%r10"
    if s != reg:
        emit2(st, "movq", s, reg)

def gen_call_extern(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # C 直调：SysV 标量编组 + 直接 call 符号（不做 dlsym/lazy/struct/varargs）。
    r: list[str] = ext_split(ins.rt)
    sig: str = r[0]
    sym: str = r[1]
    nargs: int = len(ins.uses)
    indirect: int = 0
    if sig[0:1] == "Z" and nargs > 0:
        indirect = 1
        sig = sig[1:]
        nargs -= 1
    if ext_sig_bad(sig, sym, nargs) == 1:
        fail("bad call.extern: " + ins.text)
    toks: list[str] = ext_sig_tokens(sig)
    if len(toks) == 0:
        fail("bad call.extern: " + ins.text)
    sigchars: list[str] = toks[1:]
    plan: list[list[int]] = ext_place(sig)
    if len(plan) == 0:
        fail("bad call.extern: " + ins.text)
    head: list[int] = plan[0]
    ret_struct: int = head[0]
    ret_size: int = head[1]
    ret_mask: int = head[2]
    hidden: int = head[3]
    tmp_off: int = head[4] * 8
    if hidden == 1:
        # >16B 的 MEMORY 返回：先分配对象（pa_struct_new 会破坏实参寄存器），
        # 指针暂存出参区，装完实参后放 %rdi（cffi.cpp 同序）。
        emit2(st, "movq", "$" + str(ret_size), ARG_REGS[0])
        emit1(st, "call", "pa_struct_new")
        emit2(st, "movq", "%rax", str(tmp_off) + "(%rsp)")
    # 栈实参先装（%r10 / %xmm15 当搬运 scratch），再装寄存器实参：与直调同序。
    i: int = 0
    while i < nargs:
        rec: list[int] = plan[i + 1]
        if rec[3] >= 0:
            if rec[0] == 1:
                emit2(st, "movq", src_mop(f, st, ins.uses[i]), "%r11")
                c: int = 0
                while c < rec[4]:
                    off: int = c * 8
                    nb: int = rec[1] - off
                    if nb > 8:
                        nb = 8
                    if rec[5 + 2 * c] == 1:
                        emit2(st, "movsd", str(off) + "(%r11)", "%xmm15")
                        emit2(st, "movsd", "%xmm15", str(rec[3] + off) + "(%rsp)")
                    else:
                        ext_load_chunk(st, "%r11", off, nb)
                        emit2(st, "movq", "%r10", str(rec[3] + off) + "(%rsp)")
                    c += 1
            elif rec[1] == 1:
                move_fp(st, "%xmm15", src_mop(f, st, ins.uses[i]))
                emit2(st, "movq", "%xmm15", str(rec[3]) + "(%rsp)")
            elif sigchars[i][0:1] == "C":
                ext_cb_into(st, f, ins.uses[i], sigchars[i], i, sym, "%r10")
                emit2(st, "movq", "%r10", str(rec[3]) + "(%rsp)")
            else:
                ext_arg_into(st, f, ins.uses[i], sigchars[i], "%r10")
                emit2(st, "movq", "%r10", str(rec[3]) + "(%rsp)")
        i += 1
    i = 0
    while i < nargs:
        rec = plan[i + 1]
        if rec[3] < 0:
            if rec[0] == 1:
                emit2(st, "movq", src_mop(f, st, ins.uses[i]), "%r11")
                c = 0
                while c < rec[4]:
                    off = c * 8
                    nb = rec[1] - off
                    if nb > 8:
                        nb = 8
                    if rec[5 + 2 * c] == 1:
                        emit2(st, "movsd", str(off) + "(%r11)", "%xmm" + str(rec[6 + 2 * c]))
                    else:
                        ext_load_chunk(st, "%r11", off, nb)
                        emit2(st, "movq", "%r10", ARG_REGS[rec[6 + 2 * c]])
                    c += 1
            elif rec[1] == 1:
                if sigchars[i] == "F":
                    # C float 实参：double 先收窄成单精度再进 xmm（cffi 同口径）。
                    # 用 %xmm15 当 scratch：先落 %xmm0 会在多个 F 实参时
                    # 覆盖前一个已装好的 xmm0。
                    move_fp(st, "%xmm15", src_mop(f, st, ins.uses[i]))
                    emit1(st, "cvtsd2ss", "%xmm15, %xmm15")
                    move_fp(st, "%xmm" + str(rec[2]), "%xmm15")
                else:
                    move_fp(st, "%xmm" + str(rec[2]), src_mop(f, st, ins.uses[i]))
            elif sigchars[i][0:1] == "C":
                ext_cb_into(st, f, ins.uses[i], sigchars[i], i, sym, ARG_REGS[rec[2]])
            else:
                ext_arg_into(st, f, ins.uses[i], sigchars[i], ARG_REGS[rec[2]])
        i += 1
    if hidden == 1:
        emit2(st, "movq", str(tmp_off) + "(%rsp)", ARG_REGS[0])
    if sig[len(sig) - 1] == "V":
        # C 可变参数：%al = 使用的向量寄存器数（C++ gen_call_extern 的 varargs
        # 口径；上限 8，溢出的浮点实参走栈）。head[6] 已按落点规划统计
        # （含结构体的 SSE chunk）。
        nvec: int = head[6]
        if nvec > SYSV_FP_ARGS:
            nvec = SYSV_FP_ARGS
        emit1(st, "movl", "$" + str(nvec) + ", %eax")
    elif m.plan.opt2 == 0:
        emit1(st, "xorl", "%eax, %eax")
    if indirect == 1:
        emit2(st, "movq", src_mop(f, st, ins.uses[nargs]), "%r11")
        emit1(st, "call", "*%r11")
    else:
        emit1(st, "call", sym)
    if ins.dst < 0 or f.use_count[ins.dst] == 0:
        return
    ret: str = sig[0]
    d: str = dst_mop(f, st, ins.dst)
    if ret_struct == 1:
        if hidden == 1:
            # MEMORY 返回：对象在装配实参前已分配，被调方直接写入。
            emit2(st, "movq", str(tmp_off) + "(%rsp)", "%rax")
            move_to(st, d, "%rax")
            return
        # <=16B：INTEGER chunk 依次 rax/rdx，SSE chunk 依次 xmm0/xmm1。
        # 先暂存返回值（pa_struct_new 会破坏寄存器），再分配并写回 payload。
        chunks: int = (ret_size + 7) // 8
        c: int = 0
        ic: int = 0
        fc: int = 0
        while c < chunks:
            if ((ret_mask >> c) & 1) == 1:
                if fc == 0:
                    emit2(st, "movsd", "%xmm0", str(tmp_off + 16) + "(%rsp)")
                else:
                    emit2(st, "movsd", "%xmm1", str(tmp_off + 24) + "(%rsp)")
                fc += 1
            else:
                if ic == 0:
                    emit2(st, "movq", "%rax", str(tmp_off) + "(%rsp)")
                else:
                    emit2(st, "movq", "%rdx", str(tmp_off + 8) + "(%rsp)")
                ic += 1
            c += 1
        emit2(st, "movq", "$" + str(ret_size), ARG_REGS[0])
        emit1(st, "call", "pa_struct_new")
        emit2(st, "movq", "%rax", "%r11")
        c = 0
        ic = 0
        fc = 0
        while c < chunks:
            off: int = c * 8
            nb: int = ret_size - off
            if nb > 8:
                nb = 8
            if ((ret_mask >> c) & 1) == 1:
                emit2(st, "movsd", str(tmp_off + 16 + fc * 8) + "(%rsp)", "%xmm0")
                emit2(st, "movsd", "%xmm0", str(off) + "(%r11)")
                fc += 1
            else:
                emit2(st, "movq", str(tmp_off + ic * 8) + "(%rsp)", "%r10")
                ext_store_chunk(st, "%r11", off, nb)
                ic += 1
            c += 1
        move_to(st, d, "%r11")
        return
    if ret == "v":
        fail("call.extern: v return with used dst: " + ins.text)
    if ret == "s":
        # C 返回的 char* 复制成 PyAdamasStr（NULL -> 空串，runtime 同口径）。
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", "pa_str_from_cstr")
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
        return
    if ret == "S":
        # Optional[str]：NULL -> None（runtime pa_str_from_cstr_opt 同口径）。
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", "pa_str_from_cstr_opt")
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
        return
    if ret == "f":
        move_fp(st, d, "%xmm0")
        return
    if ret == "d":
        # C int 只在 %eax 有效：符号扩展到 64 位（cffi Int32 同口径）。
        emit1(st, "movslq", "%eax, %rax")
    if ret == "u":
        # C unsigned int 只在 %eax 有效：零扩展到 64 位（cffi UInt32 同口径）。
        emit1(st, "movl", "%eax, %eax")
    if ret == "B":
        # C _Bool：非零 -> 1（cffi Bool 同口径）。
        emit1(st, "testq", "%rax, %rax")
        emit1(st, "setne", "%al")
        emit1(st, "movzbl", "%al, %eax")
    if ret == "x":
        # C char：符号扩展到 64 位（cffi Int8 同口径）。
        emit1(st, "movsbq", "%al, %rax")
    if ret == "X":
        # C unsigned char：零扩展到 64 位（cffi UInt8 同口径）。
        emit1(st, "movzbq", "%al, %rax")
    if ret == "h":
        # C short：符号扩展到 64 位（cffi Int16 同口径）。
        emit1(st, "movswq", "%ax, %rax")
    if ret == "H":
        # C unsigned short：零扩展到 64 位（cffi UInt16 同口径）。
        emit1(st, "movzwq", "%ax, %rax")
    if ret == "W":
        # C unsigned long：64 位原样（cffi UInt64 同口径）。
        emit1(st, "movq", "%rax, %rax")
    if ret == "F":
        # C float（单精度）：提升成 double（cffi Float32 同口径）。
        emit1(st, "cvtss2sd", "%xmm0, %xmm0")
        move_fp(st, d, "%xmm0")
        return
    if d != "%rax":
        emit2(st, "movq", "%rax", d)


def ext_cb_into(st: EmitState, f: Func, v: int, ch: str, p: int,
                sym: str, reg: str) -> None:
    # 回调实参：闭包值登记到签名槽，C 侧实参换成跳板地址。
    # 槽/跳板按 (chunk, 实参位置, C 符号) 去重——同一 extern 声明只有一个
    # 回调形参位置，等价于 stage0 的 IRExtern::param_cb 下标。
    key: str = ch + "|" + str(p) + "|" + sym
    idx: int = -1
    i: int = 0
    while i < len(st.cb_keys):
        if st.cb_keys[i] == key:
            idx = i
            break
        i += 1
    if idx < 0:
        st.cb_keys.append(key)
        st.cb_sigs.append(ch)
        idx = len(st.cb_sigs) - 1
    s: str = src_mop(f, st, v)
    if s != "%r10":
        emit2(st, "movq", s, "%r10")
    emit(st, "\tmovq %r10, .Lcbslot" + str(idx) + "(%rip)")
    emit(st, "\tleaq .Lcbtramp" + str(idx) + "(%rip), %r10")
    if reg != "%r10":
        emit2(st, "movq", "%r10", reg)


def emit_callback_trampolines(st: EmitState) -> None:
    # stage0 backend/codegen.cpp 的 C 回调跳板：
    #   C 侧整数/浮点各自计数；跳板把第 p 个实参按类别取源、按位置写进
    #   PyAdamas 统一约定的第 p 个整型寄存器（p >= 6 写溢出区）。
    #   逆序搬移，避免先写的目标覆盖后面还要用的整数源（(float, int)）。
    if len(st.cb_sigs) == 0:
        return
    emit(st, "")
    emit(st, "# ---- callback trampolines ----")
    i: int = 0
    while i < len(st.cb_sigs):
        ch: str = st.cb_sigs[i]
        n: int = ext_cb_count(ch)
        ret: str = ch[3]
        nstack: int = 0
        if n > len(ARG_REGS):
            nstack = n - len(ARG_REGS)
        stack_area: int = 8 * nstack
        call_sub: int = stack_area + ((8 - (stack_area % 16)) & 15)
        emit(st, "\t.align 8")
        emit(st, ".Lcbtramp" + str(i) + ":")
        emit(st, "\t.cfi_startproc")
        emit(st, "\tmovq .Lcbslot" + str(i) + "(%rip), %r10")
        emit(st, "\tsubq $" + str(call_sub) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset " + str(8 + call_sub))
        # 32 位/布尔参数按声明宽度提升到 64 位（在 C 整数源寄存器上就地做，
        # 每个源寄存器唯一，之后逆序重排只看值）。
        gi: int = 0
        j: int = 0
        while j < n:
            c: str = ch[4 + j]
            if c == "d":
                emit(st, "\tmovslq " + CB_ARG32[gi] + ", " + CB_ARG64[gi])
            elif c == "u":
                emit(st, "\tmovl " + CB_ARG32[gi] + ", " + CB_ARG32[gi])
            elif c == "B" or c == "X":
                emit(st, "\tmovzbl " + CB_ARG8[gi] + ", " + CB_ARG32[gi])
            elif c == "x":
                emit(st, "\tmovsbq " + CB_ARG8[gi] + ", " + CB_ARG64[gi])
            elif c == "h":
                emit(st, "\tmovswq " + CB_ARG16[gi] + ", " + CB_ARG64[gi])
            elif c == "H":
                emit(st, "\tmovzwq " + CB_ARG16[gi] + ", " + CB_ARG64[gi])
            if c != "f":
                gi += 1
            j += 1
        # 逆序按位置重排：第 p 个实参的同类源下标 = 它之前同类实参的个数。
        p: int = n - 1
        while p >= 0:
            c2: str = ch[4 + p]
            s: int = 0
            q: int = 0
            while q < p:
                cq: str = ch[4 + q]
                if cq == "f" and c2 == "f":
                    s += 1
                elif cq != "f" and c2 != "f":
                    s += 1
                q += 1
            if p >= len(ARG_REGS):
                off: int = 8 * (p - len(ARG_REGS))
                if c2 == "f":
                    emit(st, "\tmovq %xmm" + str(s) + ", " + str(off) + "(%rsp)")
                else:
                    emit(st, "\tmovq " + CB_ARG64[s] + ", " + str(off) + "(%rsp)")
            elif c2 == "f":
                emit(st, "\tmovq %xmm" + str(s) + ", " + ARG_REGS[p])
            else:
                if CB_ARG64[s] != ARG_REGS[p]:
                    emit(st, "\tmovq " + CB_ARG64[s] + ", " + ARG_REGS[p])
            p -= 1
        emit(st, "\txorl %eax, %eax")
        emit(st, "\tcall *(%r10)")
        emit(st, "\taddq $" + str(call_sub) + ", %rsp")
        emit(st, "\t.cfi_def_cfa_offset 8")
        if ret == "f":
            emit(st, "\tmovq %rax, %xmm0")
        emit(st, "\tret")
        emit(st, "\t.cfi_endproc")
        i += 1
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    i = 0
    while i < len(st.cb_sigs):
        emit(st, ".Lcbslot" + str(i) + ":")
        emit(st, "\t.zero 8")
        i += 1
    emit(st, "\t.text")


def ext_var_split(spec: str) -> list[str]:
    # extern var 表项 = "<符号>|<种类字母>"。
    p: int = spec.find("|")
    if p <= 0 or p + 1 >= len(spec):
        return ["", ""]
    return [spec[0:p], spec[p + 1]]
