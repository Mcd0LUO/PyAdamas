# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_builder.py —— IR 构造、块切换及虚拟寄存器分配
# 顺序契约：由 tools/selfhost_manifest.py 的 lower 组登记。
# 独立定义，种子编译时与同组声明一起投影。
# ── R43-SPLIT-HEADER 结束 ──
def is_noreturn_rt(r: Rec) -> bool:
    rec_sync(r)
    return runtime_entry(r.operands.symbol).noreturn

def fn_alloc(f: IrFn) -> int:
    v: int = f.nv
    f.nv += 1
    f.vtypes.append("")
    f.vnn.append(0)
    return v


def fn_term(f: IrFn) -> bool:
    b: BBlk = f.blocks[f.cur]
    if len(b.insts) == 0:
        return False
    last: Rec = b.insts[len(b.insts) - 1]
    if last.op == "jump" or last.op == "branch" or last.op == "return":
        return True
    # gen.await/gen.rethrow/gen.done/gen.yield 是 stage0 终止指令。
    if last.op == "gen.await" or last.op == "gen.rethrow" or last.op == "gen.done" or last.op == "gen.yield":
        return True
    if last.op == "call.rt" and is_noreturn_rt(last):
        # Keep the canonical builder’s unreachable cleanup records for the
        # legacy setjmp/exit paths. CFG readers still see a terminating call.
        return runtime_entry(last.operands.symbol).protocol != "cleanup_tail"
    return False


def builder_record(m: IrMod, f: IrFn, r: Rec) -> None:
    if fn_term(f):
        return
    r.line = m.cur_line
    rec_seal(r)
    f.blocks[f.cur].insts.append(r)


def rec_seal(r: Rec) -> None:
    r.args = operand_args(r.op, r.operands, r.uses)
    r.text = rec_body(r)
    if r.dst >= 0:
        r.text = vs(r.dst) + " = " + r.text
    elif r.dash == 1:
        r.text = "_ = " + r.text
    r.encoded = r.text


def rec_sync(r: Rec) -> None:
    if r.encoded != r.text:
        unsup("unsealed instruction: " + r.op)


def rec_simple(op: str) -> Rec:
    r: Rec = Rec()
    r.op = op
    return r


def rec_frame(op: str, value: int, index: int, other: int) -> Rec:
    r: Rec = rec_simple(op)
    if op == "gen.new":
        r.operands.frame = index
    else:
        r.uses.append(value)
        if op == "gen.set":
            r.operands.slot = index
            r.uses.append(other)
        else:
            r.operands.state = index
    return r


def rec_reference(op: str, index: int) -> Rec:
    r: Rec = rec_simple(op)
    if op == "func.code" or op == "func.addr":
        r.operands.function = index
    elif op == "import.module":
        r.operands.module_id = index
    elif op == "class.addr" or op == "obj.new":
        r.operands.class_id = index
    else:
        r.operands.global_id = index
    return r


def rec_mark(dst: int, line: int) -> Rec:
    r: Rec = rec_call("call.rt", "pa_rc_mark", [])
    r.dst = dst
    r.line = line
    r.typ = IR_INT
    rec_seal(r)
    return r


def builder_def(m: IrMod, f: IrFn, ty: str, r: Rec) -> int:
    v: int = fn_alloc(f)
    f.vtypes[v] = ty
    f.vnn[v] = lower_nn_of_body(f, r)
    r.dst = v
    r.typ = ty
    builder_record(m, f, r)
    return v


def rec_body(r: Rec) -> str:
    if r.args == "":
        return r.op
    if r.op == "super.vcall":
        return "super" + r.args
    if r.args.startswith("{"):
        return r.op + r.args
    return r.op + " " + r.args


def builder_emit(m: IrMod, f: IrFn, r: Rec) -> None:
    builder_record(m, f, r)


def rec_dispatch(op: str, recv: int, slot: int, cid: int, args: list[int]) -> Rec:
    r: Rec = rec_call(op, "", args)
    r.operands.method = slot
    r.operands.class_id = cid
    r.uses.insert(0, recv)
    return r


def rec_unary(op: str, value: int) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.uses.append(value)
    return r


def rec_pair(op: str, a: int, b: int) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.uses.append(a)
    r.uses.append(b)
    return r


def rec_number(op: str, text: str) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.operands.immediate = text
    return r


def rec_pool(op: str, index: int) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.operands.literal = index
    return r


def rec_storage(op: str, index: int, value: int) -> Rec:
    r: Rec = Rec()
    r.op = op
    if op in ("load.global", "store.global"):
        r.operands.global_id = index
    else:
        r.operands.slot = index
    if value >= 0:
        r.uses.append(value)
    return r


def rec_call(op: str, name: str, args: list[int]) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.uses = args[:]
    if op == "call.rt" or op == "call.extern":
        r.operands.symbol = name
    return r


def rec_call_sequence(op: str, values: list[int]) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.uses = values[:]
    return r


def rec_index(op: str, base: int, index: int, value: int) -> Rec:
    r: Rec = Rec()
    r.op = op
    r.uses.append(base)
    r.uses.append(index)
    if value >= 0:
        r.uses.append(value)
    return r


def rec_field(op: str, base: int, offset: int, value: int) -> Rec:
    r: Rec = rec_unary(op, base)
    r.operands.offset = offset
    if value >= 0:
        r.uses.append(value)
    return r


def fn_new_block(f: IrFn, name: str) -> int:
    b: BBlk = BBlk(name)
    f.blocks.append(b)
    return len(f.blocks) - 1

def fn_switch(f: IrFn, b: int) -> None:
    f.cur = b


def fn_slot_new(f: IrFn, ty: str) -> int:
    f.slot_ty.append(ty)
    f.ownership.allocate()
    f.ann_unknown.append(0)
    f.slot_names.append("")
    f.slot_ids.append(len(f.slot_ty) - 1)
    return len(f.slot_ty) - 1


def fn_slot_find(f: IrFn, name: str) -> int:
    i: int = 0
    while i < len(f.slot_names):
        if f.slot_names[i] == name:
            return f.slot_ids[i]
        i += 1
    return -1
