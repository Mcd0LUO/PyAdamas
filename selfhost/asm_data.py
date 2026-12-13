# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_data.py —— 字符串转义、常量与类元数据（R75 从 asm_func 段尾切出）。
# 顺序契约：asm_func.py → asm_data.py → asm.py（保持原顺序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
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

def lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def str_hash(s: str) -> int:
    h: int = 1469598103934665603
    data: list[int] = u_utf8(s)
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
    data: list[int] = u_utf8(s)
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


def dyn_named_method(ci: int, name: str, fn: Func, fl: int) -> list[int]:
    # class_info 的 call_sig 排除接收者；参数个数不能由 ABI 参数总数代替。
    cl: Cls = CLASSES[ci]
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
    if is_class_factory_method(cl.method_defs[j]) == 1:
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

def ir_name_owned_by_ancestor(irname: str, cid: int) -> int:
    # 继承 vtable 槽里的实现必须属于某个祖先类（R68：多继承按 MRO 表检查）。
    if cid < 0 or cid >= len(CLASSES):
        return 0
    ms: list[int] = CLASSES[cid].mro
    if len(ms) > 1:
        k: int = 1
        while k < len(ms):
            if ir_method_name_opt(irname, CLASSES[ms[k]].name) != "":
                return 1
            k += 1
        return 0
    k = CLASSES[cid].base_cid
    while k >= 0:
        if ir_method_name_opt(irname, CLASSES[k].name) != "":
            return 1
        k = CLASSES[k].base_cid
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
    if (tt == "int" or tt == "bool" or tt == "float" or tt == "u64" or
            tt == "i8" or tt == "i16" or tt == "i32" or tt == "u8" or tt == "u16" or tt == "u32"):
        # R39：float 字段在 -O0 里就是 8 字节原始字（field.get/set 都 movq，
        # double 位模式直接搬），dtor/gcrel 口径与 int 相同（非堆）。
        return 0
    if tt == "str":
        return 1
    # R74 模块链：bytes/file 字段是 RC 堆指针（io.BytesIO.data / 文件对象字段；
    # dtor/gcrel 口径与 str 同）。
    if tt == "bytes" or tt == "file":
        return 1
    if tt == "big":
        # R39 G10：big 字段是 8 字节 RC 堆指针（dtor/gcrel 口径与 str 同）。
        return 1
    if tt[0:5] == "list[" or tt[0:5] == "dict[" or tt[0:5] == "type[" or tt[0:6] == "tuple[":
        return 1
    # R61 B01：unknown 域字段（object/Any 注解，或 None join 的隐式字段）：
    # stage0 field_heap=2 —— 析构/GC 释放都走注册表 pa_rc_dec_unknown。
    if tt == "unknown":
        return 2
    i: int = 0
    while i < len(m.cls_names):
        if m.cls_names[i] == tt:
            return 1
        i += 1
    fail("class field type not modeled: " + t)
    return 0

# ── R57 T-COV async：gen.* 指令发射（stage0 backend/ops.cpp Gen* 分支）────────
def gen_gen_new(st: EmitState, m: Module, f: Func, ins: Inst) -> None:
    # backend/ops.cpp IrOp::GenNew：n_slots / resume / gcrel / frame_kind 四实参。
    gi: int = ins.ival
    if gi < 0 or gi >= len(m.gen_n_slots):
        fail("gen.new: generator metadata missing (canonical lower side channel required)")
    emit2(st, "movq", "$" + str(m.gen_n_slots[gi]), ARG_REGS[0])
    emit2(st, "leaq", entry_ref(m.gen_resume[gi]) + "(%rip)", ARG_REGS[1])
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
EXT_RET_CHARS: str = "idfsv"
EXT_ARG_CHARS: str = "idfsbl"
EXT_IDENT_CHARS: str = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"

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
    if EXT_RET_CHARS.find(sig[0]) < 0:
        return 1
    if len(sig) - 1 != nargs:
        return 1
    k = 1
    while k < len(sig):
        if EXT_ARG_CHARS.find(sig[k]) < 0:
            return 1
        k += 1
    return 0

def ext_arg_into(st: EmitState, f: Func, v: int, c: str, reg: str) -> None:
    # 把一个标量实参装进整型寄存器 reg。s/b/l 先取 payload（NULL 原样传，
    # 不解引用——与 backend/cffi.cpp 的 arg_into 同口径）。
    s: str = src_mop(f, st, v)
    off: int = -1
    if c == "s" or c == "b":
        off = 24
    elif c == "l":
        off = 16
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
    if ext_sig_bad(sig, sym, len(ins.uses)) == 1:
        fail("bad call.extern: " + ins.text)
    types: list[str] = []
    k: int = 1
    while k < len(sig):
        types.append("float" if sig[k] == "f" else "int")
        k += 1
    locs: list[list[int]] = classify_args(types)
    # 栈实参先装（%r10 / %xmm15 当搬运 scratch），再装寄存器实参：与直调同序。
    i: int = 0
    while i < len(ins.uses):
        if locs[i][2] >= 0:
            if locs[i][0] == 1:
                move_fp(st, "%xmm15", src_mop(f, st, ins.uses[i]))
                emit2(st, "movq", "%xmm15", str(locs[i][2]) + "(%rsp)")
            else:
                ext_arg_into(st, f, ins.uses[i], sig[i + 1], "%r10")
                emit2(st, "movq", "%r10", str(locs[i][2]) + "(%rsp)")
        i += 1
    i = 0
    while i < len(ins.uses):
        if locs[i][1] >= 0:
            if locs[i][0] == 1:
                move_fp(st, "%xmm" + str(locs[i][1]), src_mop(f, st, ins.uses[i]))
            else:
                ext_arg_into(st, f, ins.uses[i], sig[i + 1], ARG_REGS[locs[i][1]])
        i += 1
    if ASM_OPT2[0] == 0:
        emit1(st, "xorl", "%eax, %eax")
    emit1(st, "call", sym)
    if ins.dst < 0 or f.use_count[ins.dst] == 0:
        return
    ret: str = sig[0]
    d: str = dst_mop(f, st, ins.dst)
    if ret == "v":
        fail("call.extern: v return with used dst: " + ins.text)
    if ret == "s":
        # C 返回的 char* 复制成 PyAdamasStr（NULL -> 空串，runtime 同口径）。
        emit2(st, "movq", "%rax", "%rdi")
        emit1(st, "call", "pa_str_from_cstr")
        if d != "%rax":
            emit2(st, "movq", "%rax", d)
        return
    if ret == "f":
        move_fp(st, d, "%xmm0")
        return
    if ret == "d":
        # C int 只在 %eax 有效：符号扩展到 64 位（cffi Int32 同口径）。
        emit1(st, "movslq", "%eax, %rax")
    if d != "%rax":
        emit2(st, "movq", "%rax", d)

# ── R59 B07：asyncio 模块成员表 / Task·Future 方法集的 asm 侧（段尾，避开
# canonical splice 的 asm.py 裁尾）──────────────────────────────────────
