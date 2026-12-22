# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_parse_meta.py —— selfhost/asm_parse.py 第 1/2 段（原行 1-796，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：asm_parse_meta.py → asm_parse.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# selfhost/asm.py —— 后端自举第二步：IR 文本 -> x86-64 asm（-O0，与 stage0 `pyadamas asm -O0` 逐字节对拍）
#
# 输入：stage0 `pyadamas ir -O0 <src>` 的文本 dump + 源文件路径。
# 输出：stdout 上的 GNU as 汇编，目标是与 stage0 后端对同一 IR 的发射结果逐字节相同。
#
# 支持子集（边界见 docs/arch/69-selfhost-asm.md）：
#   * 命名槽：int/bool 参数与局部变量，按 -O0 的「热度」规则提升到 callee-saved 寄存器
#     （PYADAMAS_NO_RA=1 口径），含帧布局/序言/尾声/CFI；
#   * 多基本块：if/while 的 jump/branch/label 编号、循环头 .p2align 5 对齐、逐行调试表；
#   * 直接调用 call.direct（int 实参/返回值）、runtime 调用（print(int) 系与 RC/shutdown）；
#   * 整数 + - * & | ^ << >> **、// %（变量除数 idivq + Python 符号修正；常数除数
#     复刻 div_const 强度削减：2 的幂 sarq/andq、mulhi 魔数、65 位魔数）、单目
#     - ~ not、比较+分支融合、load/store slot、load/store global。
# 不支持的一律显式报错（exit 2），不允许静默产出错 asm。
from dataclasses import dataclass
import sys

ENTRY_SYM: str = "pyadamas$_1_1entry_1_1$v$0"


# Stable native names (the historical public declaration). Never append
# program types here: those belong to a single TargetTypes instance.
CLASS_TYPE_NAMES: list[str] = NAT_IR_TYS


class TargetTypes:
    def __init__(self) -> None:
        self.tagged: int = 0
        self.local: list[str] = []
        self.imported: list[str] = []
        self.aliases: list[str] = []
        self.structs: list[str] = []


class OutputPlan:
    def __init__(self) -> None:
        # Standalone IR has no build request. All functions of one module
        # share this plan, including functions decoded lazily in a worker.
        self.types: TargetTypes = TargetTypes()
        self.identity: ModuleIdentity = ModuleIdentity("")
        self.prefix: str = ENTRY_SYM
        self.opt2: int = 0
        self.policy: EmissionPolicy = EmissionPolicy(False)
        self.link_closure: int = 0
        self.linear_ra: int = 1
        self.caller_ra: int = 0
        self.slot_alias: int = 1
        self.target: str = TARGET_SYSV.name
        self.abi: TargetABI = ABI_SYSV
        # P31 离线 PGO：配置/档案只在 bind_output_plan_target 读取一次。
        self.pgo_train: int = 0
        self.pgo_schema: str = ""
        self.pgo_valid: int = 0
        self.pgo_source: str = ""
        self.pgo_opt: str = ""
        self.pgo_target: str = ""
        self.pgo_cfg: str = ""
        self.pgo_blocks: dict[str, int] = {}
        self.pgo_reason: str = ""
        self.pgo_cfg_checked: int = 0
        self.pgo_warned: int = 0
        self.pgo_confirm: str = ""
        self.pgo_requested: int = 0
        self.pgo_used_branches: int = 0
        self.pgo_cfg_pre: str = ""
        self.pgo_cfg_captured: int = 0


def bind_output_plan(plan: OutputPlan, identity: ModuleIdentity, opt2: int, link: int) -> None:
    plan.identity = identity
    plan.prefix = ENTRY_SYM if identity.entry == 1 else module_prefix(identity.runtime_name)
    plan.opt2 = opt2
    plan.link_closure = link


def bind_output_plan_target(plan: OutputPlan, target: str) -> None:
    norm: str = normalize_target_name(target)
    if norm == "":
        norm = TARGET_SYSV.name
    plan.target = norm
    plan.abi = target_abi_for(norm)
    # Environment settings are fixed at binding, not on first use in a process.
    if plan.opt2 == 1:
        plan.linear_ra = 1 if os.getenv("PYADAMAS_NO_RA") == None else 0
        plan.caller_ra = 1 if os.getenv("PYADAMAS_RA_CALLER") == "1" else 0
        plan.slot_alias = 0 if os.getenv("PYADAMAS_RA_SLOTALIAS") == "0" else plan.linear_ra
    pgo_configure(plan, norm)


def target_has_class(types: TargetTypes, name: str) -> bool:
    if name in types.local or name in types.imported:
        return True
    return False


def target_bind_facts(types: TargetTypes, facts: LoweringFacts) -> None:
    types.tagged = facts.type_tags
    types.aliases = facts.aliases
    types.imported = facts.imported_classes
    types.structs = facts.structs

# x86-64 SysV 的 callee-saved 提升池（cpp-final:src/common/target_abi.h 的 kCalleePool）。
SLOT_REGS: list[str] = ["%rbx", "%r12", "%r13", "%r14", "%r15", "%rbp"]
MAX_SLOT_REGS: int = 6
# SysV 整型实参寄存器（cpp-final:src/common/target_abi.h 的 kSysVArgInt）。
ARG_REGS: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
SYSV_FP_ARGS: int = 8
BIG: int = 1 << 60
# T-SPEED：32 位字位图的字掩码（活跃性位图 OR/AND/NOT 用，避免 1<<63 溢出）。
FULL32: int = 0xFFFFFFFF
# T-SPEED：%fs 线程局部符号文本常量（原 rt_tls() 每次两段拼接；emit 热路径常驻）。
TLS_TEMP_LEN: str = "%fs:temp_len@tpoff"
TLS_TEMP_CAP: str = "%fs:temp_cap@tpoff"
TLS_TEMP_STACK: str = "%fs:temp_stack@tpoff"
TLS_PTAG_IN: str = "%fs:pa_ptag_in@tpoff"
TLS_PTAG_LEN: str = "%fs:pa_ptag_len@tpoff"

# bin 算子编号（与 cpp-final:src/ir/ops.h 的 BinKind 顺序一致；parse_inst 把算子名映射成这个）。
BIN_ADD: int = 0
BIN_SUB: int = 1
BIN_MUL: int = 2
BIN_DIV: int = 3
BIN_FLOORDIV: int = 4
BIN_MOD: int = 5
BIN_POW: int = 6
BIN_BITAND: int = 7
BIN_BITOR: int = 8
BIN_BITXOR: int = 9
BIN_SHL: int = 10
BIN_SHR: int = 11

# un 算子编号（UnKind：Neg/Pos/BitNot/Not）。
UN_NEG: int = 0
UN_POS: int = 1
UN_BITNOT: int = 2
UN_NOT: int = 3

# gen_div_const 的模式码（cpp-final:src/backend/div.h）。
DIV_MODE_TRUNC: int = 0
DIV_MODE_FLOOR: int = 1
DIV_MODE_MOD: int = 2


@dataclass
class Inst:
    text: str
    op: str
    dst: int
    uses: list[int]
    gidx: int
    sidx: int
    ival: int
    tgt: int
    tgt2: int
    rt: str
    func: int
    typ: str
    line: int
    # M4：内联来源函数下标（IR 文本不可见，由 opt 管线进程内池交接；-1 = 本函数）。
    # 必须显式给（dataclass 字段默认值在自举 dataclass 展开里只收字面量，-1 是非字面量）。
    origin: int


class Block:
    def __init__(self, blk: int, name: str, insts: list[Inst]) -> None:
        self.blk: int = blk
        self.name: str = name
        self.insts: list[Inst] = insts


class Param:
    def __init__(self, slot: int, ty: str) -> None:
        self.slot: int = slot
        self.ty: str = ty


class Func:
    def __init__(self, idx: int, irname: str, ret: str, params: list[Param],
                 slot_ty: list[str], blocks: list[Block], plan: OutputPlan) -> None:
        self.plan: OutputPlan = plan
        self.types: TargetTypes = plan.types
        self.idx: int = idx
        self.irname: str = irname
        self.ret: str = ret
        self.params: list[Param] = params
        self.strvec_reader: int = 0  # proven read-only formal position + 1; zero means unknown
        self.slot_ty: list[str] = slot_ty
        self.n_named: int = len(slot_ty)
        self.blocks: list[Block] = blocks
        self.frame: FrameFacts = FrameFacts()
        self.inlined: InlineFacts = InlineFacts()
        # ── 分析结果 ──
        self.nv: int = 0
        self.vec_eh: int = -1  # computed only on the final, immutable block graph
        self.vtypes: list[str] = []
        # G12：const.str vreg 的字面量文本与 UTF-8 字节长度（-1 = 非 const.str）。
        # 用于 cpp-final:src/backend/ops_cmp.cpp cmp_strconst_operand 的字面量特化判据。
        self.cstr_txt: list[str] = []
        self.cstr_len: list[int] = []
        self.use_count: list[int] = []
        self.cross_block: list[int] = []
        self.def_count: list[int] = []
        self.def_pos: list[int] = []
        self.def_block: list[int] = []
        # P0：唯一 const.int 定义的值（stage0 vreg_def_inst 的 -O0 子集）。
        # gen_div_const 的 wide-pow2 判据用：常数被物化成寄存器/槽时也能识别除数。
        self.cdef_val: list[int] = []
        self.first_use: list[int] = []
        self.last_use: list[int] = []
        self.live_lo: list[int] = []
        self.live_hi: list[int] = []
        self.live_in_bits: list[list[int]] = []
        self.live_out_bits: list[list[int]] = []
        self.fp_reserved: int = 0
        self.vreg_slot: list[int] = []
        self.self_body: str = ""
        self.self_limit: str = ""
        self.self_jcc: str = ""
        self.n_vreg_slots: int = 0
        # One selected program per function, including its final physical homes.
        self.machine: MachineFunction = MachineFunction()
        self.gimm_val: list[int] = []
        # M4：跨块 vreg 提升后剩余的块内临时寄存器池（%r8/%r9 子集）。
        self.o2_block_pool: list[str] = []
        # M4：-O2 寄存器提升结果（vreg -> 寄存器名；空 = 住栈槽）。
        self.o2_vreg_reg: list[str] = []
        self.slot_reg: list[str] = []
        self.n_saved: int = 0
        # M4 layout：块发射顺序（stage0 cpp-final:src/backend/layout.cpp 计划；空 = IR 序）。
        # layout_next[b] = 发射顺序下 b 的下一块（-1 = 末块），供落点省跳判据。
        self.layout_order: list[int] = []
        self.layout_next: list[int] = []
        self.layout_hot_body: list[int] = []
        self.loop_depth: list[int] = []
        self.layout_backedge: list[int] = []
        self.layout_raw_lh: list[int] = []
        # M4 pin：形参入口 ABI 寄存器直通表（槽 -> "%rdi"…；空 = 未直通）。
        # 由 asm_o2_pin.o2_pin_analyze 在 analyze_func 里填（-O0 恒空）。
        self.pin_entry: list[str] = []
        # M4 fpslot：-O2 浮点命名槽提升结果（槽号，按 score 降序）。
        # fp_masks[b][i] = 指令 i 执行后仍存活的提升槽位掩码（bit j = fp_slots[j]）。
        # 由 asm_o2_fpslot.o2_fpslot_analyze 在 analyze_func 里填（-O0 恒空）。
        self.fp_slots: list[int] = []
        self.fp_masks: list[list[int]] = []
        # rawdata：list_data_ptr 提出的裸 data 指针基址（C++ Inst::raw_data_base
        # 的文本重建；见 asm_sort.anal_raw_bases）。-O0 恒空。
        self.raw_base: list[int] = []
        # T-COV async：resume 函数（gen 帧 ABI：%r15 = 堆帧基址；槽在
        # 8*(10+s)(%r15)；callee-saved 只有 %r15）。saved_regs = pop/push 顺序表。
        self.is_gen: int = 0
        # M4：stage0 can_fuse 的 gc_scan_slot_ 残留集合（C++ 的生成器分支
        # 不重置这个 per-module 数组，生成器函数沿用上一个非生成器函数的
        # owned+scan 槽集合）——用于复刻「生成器不融合写变量槽」的发射形态。
        self.gc_scan_slots: list[int] = []
        # 生成器/协程创建包装（槽表抄自 resume，slot_owned 为空 → 无
        # GC 帧记录/槽扫描；stage0 cw->slot_owned 同口径）。
        self.is_gen_wrapper: int = 0
        self.saved_regs: list[str] = []
        self.loop_header: list[int] = []
        self.self_rec: int = 0
        self.out_bytes: int = 0
        self.pad: int = 0
        self.bytes: int = 0
        # 非负打标（stage0 lower 的 vreg_nonneg 在 -O0 的可见子集）：常数除数
        # 的 mulhi 快路径只在被除数可证非负时启用，asm 必须逐位复刻这个判据。
        self.nn: list[int] = []
        # T-COV-2：堆闭包函数（被 func.code 引用）的隐藏 env 槽：入口由
        # cpp-final:src/backend/block.cpp 从 %r10 写入。IR dump 不带 env_slot，由 mark_env_funcs
        # 按「func.code 目标 = 该函数」推断（env 槽恒为最后一个槽，类型 unknown）。
        self.has_env: int = 0
        self.env_slot: int = -1
        # 帧记录（cpp-final:src/backend/block.cpp build_frame_scan_info + frame_.owned/scan）：
        # IR dump 不带 owned/unknown/scan_mask，asm.py 从槽类型 + store 点推导。
        # 记录头 6 字：prev/n/临时区起点/临时区字数/临时区位图/CFA。
        self.locals: int = 0
        self.rec_words: int = 0
        self.owned: list[int] = []
        self.owned_unknown: list[int] = []
        self.scan: list[int] = []
        self.scan_words: int = 0
        self.scan_mask: list[int] = []
        self.rec_entries: int = 0
        # P3 shadow tag（stage0 cpp-final:src/backend/block.cpp 的 tag_.vreg_tag/slot_tag）：
        # 每个 unknown vreg / unknown 命名槽一个专属字（tag 区在 vreg 栈槽区
        # 之上、帧记录之下）。门控关时全 0/空。
        self.n_tag_words: int = 0
        self.slot_tag: list[int] = []
        self.vreg_tag: list[int] = []


class Module:
    def __init__(self, globals_: list[str], strings: list[str], pubs: list[int],
                 funcs: list[Func], plan: OutputPlan) -> None:
        self.plan: OutputPlan = plan
        self.types: TargetTypes = plan.types
        self.globals: list[str] = globals_
        self.strings: list[str] = strings
        self.span_weights: list[int] = []
        self.env_slots: list[int] = []
        self.debug_origins: list[list[int]] = []
        self.pubs: list[int] = pubs
        # Big literals are carried by the lowered module, not the IR text.
        self.bigs: list[str] = []
        # IR dump 的 global 行带类型（big 判定需要；stage0 mentions_big 口径）。
        self.global_tys: list[str] = []
        # Per-module import symbols, indexed by import.module.
        self.imports: list[str] = []
        # Per-function handler facts, absent for standalone text assembly.
        # （asm_ir 纯 IR 模式）：老 setjmp 函数在该模式下不做 hazard 判据。
        self.handler_flags: list[int] = []
        # Indirect calls boxing float arguments, identified by
        # "<函数下标>:<结果 vreg>"，asm 侧按 (f.idx, ins.dst) 查。
        self.dyn_box_sites: list[str] = []
        # M4：stage0 AsmGen::gc_scan_slot_ 的跨函数残留（见 Func.gc_scan_slots）。
        self.gc_scan_slots: list[int] = []
        # Generator descriptors and per-function flags from the lowered module.
        # "<n_slots>|<resume_fidx>|<frame_kind>|<slot>:<kind>,..."；gen_flags 每
        # 函数一标志（1 = resume，gen 帧 ABI）。纯 IR 模式两个池都为空 → gen.*
        # op fail-closed（不允许静默产出错 asm）。
        self.gen_meta: list[str] = []
        self.gen_flags: list[int] = []
        # 解析后的生成器表（下标 = gen.new 的 gidx）。gen_kinds 每项是扁平
        # [slot0, kind0, slot1, kind1, ...]（gcrel 释放顺序按槽号升序 = 本序）。
        self.gen_n_slots: list[int] = []
        self.gen_resume: list[int] = []
        self.gen_fk: list[int] = []
        self.gen_kinds: list[list[int]] = []
        self.funcs: list[Func] = funcs
        # C 全局变量表（.cpya 的 extern var）：下标 = load.extern/store.extern
        # 的 gidx；每项 = "<符号>|<种类字母>"（种类字母同 lower_cimport 的 kind）。
        self.extern_vars: list[str] = []
        self.srcpath: str = ""
        self.defnames: list[str] = []
        self.deflines: list[int] = []
        # classself：类表（IR dump 的 class 行）+ 由源代码补齐的字段/方法名
        # 以及派生元数据（named slots/fields/own_slots/稳定类 id）。
        self.layouts: list[ClassLayout] = []
        self.cls_names: list[str] = plan.types.local
        self.cls_nfields: list[int] = []
        self.cls_dict_off: list[int] = []
        self.cls_vtables: list[list[int]] = []
        self.cls_quals: list[str] = []
        self.cls_ids: list[int] = []
        self.cls_own: list[list[int]] = []
        # cover2：单继承的 MRO 链（self + 基类链；扁平类 = [self]）。
        self.cls_mro: list[list[int]] = []
        self.cls_named: list[int] = []
        self.ns_names: list[list[str]] = []
        self.ns_slots: list[list[int]] = []
        # cover2：named 槽的 flags（bit0 float 形参 / bit1 float 返回 /
        # bit5 不可动态调用）与逐形参 float 掩码（dyn 包装器解盒用）。
        self.ns_flags: list[list[int]] = []
        self.ns_min: list[list[int]] = []
        self.ns_max: list[list[int]] = []
        self.nf_names: list[list[str]] = []
        self.nf_offs: list[list[int]] = []
        # 类字段堆类型位图（1 = 已知堆指针）。IR dump 的 class 行只有
        # 字段数，堆字段要从源代码注解补（与 dtor/gcrel 发射同口径）。
        self.cls_field_heap: list[list[int]] = []
        self.cls_has_dtor: list[int] = []
        # P0：dunder 槽表 [__eq__, __lt__, __hash__, __del__, __str__, __repr__]
        # 的 vtable 槽号（stage0 class_lower 的 eq_slot/...；-1 = 无）。
        self.cls_dun: list[list[int]] = []
        # 任一类的 del_slot>=0 → 发 pa_has_del_classes 强符号（rt_del.c 弱定义覆盖）。
        self.has_del_class: int = 0
        self.has_named_classes: int = 0
        # P3 shadow tag 门控（stage0 cpp-final:src/backend/codegen.cpp：模块含
        # AnyArith/AnyCmp/AnyNeg/AnyBigBinary/AnyInvert 即开）。-1 = 未分析。
        self.tags_on: int = -1


@dataclass
class Src:
    names: list[str]
    lines: list[int]
    cls_names: list[str]
    cls_fields: list[list[str]]
    cls_methods: list[list[str]]
    cls_field_tys: list[list[str]]


@dataclass
class IndexMiss:
    label: str
    resume: str
    dst: str
    floating: int
    line: int
    origin: int


class EmitState:
    def __init__(self, nv: int) -> None:
        self.abi: TargetABI = ABI_SYSV
        self.out: list[str] = []
        self.cur_block: int = -1
        # B13：模块是否维护存活堆索引（stage0 !disable_unknown_index_）——
        # 内联元组快路径据此决定 pa_tuple_inline_finish 补登记还是裸 leaq。
        self.span_needs_index: int = 0
        self.unknown_index_on: int = 0
        self.relocate: int = 0
        self.parallel_eh: list[str] = []
        self.lc: list[int] = [0]
        self.dbgseq: list[int] = [0]
        # G15 零开销异常：当前函数的保护区标签（stage0 prepare_eh_plan 在
        # 函数开头按块/指令顺序预分配 .LehB_/.LehE_/.LehLP_），以及模块级
        # 每个函数一份 LSDA 计划（.cfi_lsda 的位置与表体都要按同一序号）。
        self.ehb: list[str] = []
        self.ehe: list[str] = []
        self.ehlp: list[str] = []
        self.ehb_seq: list[int] = [0]
        self.ehe_seq: list[int] = [0]
        self.ehlp_seq: list[int] = [0]
        self.eh_plan_func: list[str] = []
        self.eh_plan_beg: list[list[str]] = []
        self.eh_plan_end: list[list[str]] = []
        self.eh_plan_lp: list[list[str]] = []
        self.rec_fn: list[int] = []
        self.rec_origin: list[int] = []
        self.rec_label: list[str] = []
        self.rec_line: list[int] = []
        self.cur_loc: int = 0
        self.cur_fi: int = -1
        self.outline_reads: int = 0
        self.index_misses: list[IndexMiss] = []
        self.dst_loc: str = ""
        self.cur_pos: int = 0
        # T-SPEED：块内 vreg 状态改「世代戳」惰性失效——emit_block 每块只
        # gen+1，不再按 nv 重建 alias/cv 列表（原 O(Σ nb*nv) 分配是 emit 主成本之一）。
        self.gen: int = 1
        self.cur_insts: list[Inst] = []
        self.alias: list[str] = []
        self.alias_gen: list[int] = []
        self.alias_set: list[int] = []
        self.cv_gen: list[int] = []
        # 可延迟常量的前格式化立即数文本（"$N"），使用者直接当立即数。
        self.cv_str: list[str] = []
        # C 回调跳板签名表（按 "chunk|实参位置|C符号" 去重；签名编码
        # 见 asm_data.py 的 EXT_CB / lower_cimport.cabi_cb_kind）。
        self.cb_sigs: list[str] = []
        self.cb_keys: list[str] = []
        i: int = 0
        while i < nv:
            self.alias.append("")
            self.alias_gen.append(-1)
            self.cv_gen.append(-1)
            self.cv_str.append("")
            i += 1


# Numeric fixups are emitted only by private parallel workers: local
# labels, debug records and exception tables use separate counters.
def asm_number(st: EmitState, n: int, domain: int) -> str:
    if st.relocate == 0:
        return str(n)
    return chr(1) + str(3 * n + domain) + chr(2)


def new_state(nv: int) -> EmitState:
    return EmitState(nv)


def new_state_for_plan(nv: int, plan: OutputPlan) -> EmitState:
    st: EmitState = EmitState(nv)
    st.abi = plan.abi
    return st


def fail(msg: str) -> None:
    sys.stderr.write("asm.py: error: " + msg + "\n")
    sys.exit(2)


def split_ws(s: str) -> list[str]:
    res: list[str] = []
    cur: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        if c in (" ", "\t"):
            if cur != "":
                res.append(cur)
                cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        res.append(cur)
    return res


def find_sub(s: str, sub: str) -> int:
    return s.find(sub)


def strip_end(s: str, suffix: str) -> str:
    if len(s) >= len(suffix) and s[len(s) - len(suffix):] == suffix:
        return s[:len(s) - len(suffix)]
    return s


def strip_comma(s: str) -> str:
    if len(s) > 0 and s[len(s) - 1] == ",":
        return s[:len(s) - 1]
    return s


def strip_ws(s: str) -> str:
    return type_trim(s)


def parse_vreg(tok: str) -> int:
    if len(tok) < 2 or tok[0] != "%":
        fail("bad vreg token: " + tok)
    return int(tok[1:])


def parse_int_tok(tok: str) -> int:
    t: str = strip_comma(tok)
    if len(t) < 2 or t[0] != "%":
        fail("bad vreg token: " + tok)
    return int(t[1:])


def parse_block_ref(tok: str) -> int:
    t: str = strip_comma(tok)
    if len(t) < 2 or not t.startswith("bb"):
        fail("bad block ref: " + tok)
    return int(t[2:])


def parse_call_args(txt: str) -> list[int]:
    res: list[int] = []
    cur: str = ""
    i: int = 0
    while i < len(txt):
        c: str = txt[i]
        if c in (",", " "):
            if cur != "":
                res.append(parse_vreg(cur))
                cur = ""
        else:
            cur += c
        i += 1
    if cur != "":
        res.append(parse_vreg(cur))
    return res


def read_text(path: str) -> str:
    f = open(path, "r")
    t: str = f.read()
    f.close()
    return t


def read_ir_text(path: str) -> str:
    # G3：IR dump 的字符串常量把 CR 原样写进 "..."（stage0 Constant::quote
    # 只转义 " \\ \n \t），通用换行读取会把常量里的 CR 折成 LF，行结构被破坏
    # （首个受影响形态：string #N = "<CR>" (pub 1)）。IR 必须 newline="" 原样读。
    f = open(path, "r", newline="")
    t: str = f.read()
    f.close()
    return t


# ── G21：隐式字段（源码扫描）────────────────────────────────────────
# IR dump 的 class 行只有字段数，字段名/堆位图要从源码补。stage0 允许
# __init__/方法体里的 self.x = v 自动长字段（typecheck add_implicit_field +
# 定型）：可定型字段按名字字典序预建，其余按首写序追加。这里用文本扫描
# 复刻同一顺序；类型只需分类到 heap/标量（field_heap_of 口径）。


def imp_src_ident_ok(t: str) -> bool:
    if not t:
        return False
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
                (c >= "0" and c <= "9") or c == "_"):
            return False
        i += 1
    return True


def imp_src_ann_ok(t: str, cls_all: list[str]) -> bool:
    if t in ("int", "bool", "str", "float"):
        return True
    if t.startswith("list[") or t.startswith("dict[") or t.startswith("tuple["):
        return True
    return t in cls_all


def imp_src_lookup(t: str, flds: list[str], ftys: list[str],
                   imp_names: list[str], imp_tys: list[str],
                   mpn: list[str], mpa: list[str],
                   lpn: list[str], lpa: list[str]) -> str:
    i: int = 0
    while i < len(mpn):
        if mpn[i] == t:
            return "@" + mpa[i]
        i += 1
    # G21：方法局部名（顺序文本扫描；未知类型记 ""）。
    i = 0
    while i < len(lpn):
        if lpn[i] == t:
            if lpa[i] == "":
                return ""
            return lpa[i]
        i += 1
    i = 0
    while i < len(imp_names):
        if imp_names[i] == t:
            return imp_tys[i]
        i += 1
    i = 0
    while i < len(flds):
        if flds[i] == t:
            return ftys[i]
        i += 1
    return ""


def imp_src_find_op(t: str) -> int:
    depth: int = 0
    i: int = 0
    while i < len(t):
        c: str = t[i]
        if c == chr(34) or c == chr(39):
            q: str = c
            i += 1
            while i < len(t) and t[i] != q:
                i += 1
            i += 1
            continue
        if c in ("(", "[", "{"):
            depth += 1
        elif c in (")", "]", "}"):
            depth -= 1
        elif depth == 0 and i > 0:
            if c in ("+", "*", "/", "%", "&"):
                return i
            if c in ("|", "^"):
                return i
            if c == "-" and i + 1 < len(t) and t[i + 1] == " ":
                return i
        i += 1
    return -1


def imp_src_type(rhs: str, cls_all: list[str], flds: list[str],
                 ftys: list[str], imp_names: list[str], imp_tys: list[str],
                 mpn: list[str], mpa: list[str],
                 lpn: list[str], lpa: list[str], ctx: str) -> str:
    t: str = strip_ws(rhs)
    if not t:
        fail("implicit field " + ctx + " empty initializer")
    if t in ("True", "False"):
        return "bool"
    if t == "None":
        fail("implicit field " + ctx + " = None")
    c0: str = t[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if len(t) > 1 and c0 == "f":
        c1: str = t[1]
        if c1 == chr(34) or c1 == chr(39):
            return "str"
    if c0 == "[":
        return "list[int]"
    if c0 == "{":
        return "dict[str, int]"
    if len(t) > 5 and t.startswith("self."):
        at: str = t[5:]
        if imp_src_ident_ok(at):
            ty0: str = imp_src_lookup(at, flds, ftys, imp_names, imp_tys, mpn,
                                     mpa, lpn, lpa)
            if len(ty0) > 0 and ty0[0] == "@":
                return imp_src_ann_type(ty0[1:], cls_all, ctx)
            if ty0 != "":
                return ty0
    ok: bool = True
    j: int = 0
    while j < len(t):
        c: str = t[j]
        if c < "0" or c > "9":
            if not (j == 0 and c == "-"):
                ok = False
        j += 1
    if ok:
        return "int"
    if imp_src_ident_ok(t):
        ty1: str = imp_src_lookup(t, flds, ftys, imp_names, imp_tys, mpn, mpa,
                                  lpn, lpa)
        if len(ty1) > 0 and ty1[0] == "@":
            return imp_src_ann_type(ty1[1:], cls_all, ctx)
        if ty1 != "":
            return ty1
        fail("implicit field " + ctx + " initializer unknown name: " + t)
    p: int = find_sub(t, "(")
    if p > 0 and len(t) > 0 and t[len(t) - 1] == ")":
        nm: str = strip_ws(t[:p])
        for item in cls_all:
            if item == nm:
                return nm
        fail("implicit field " + ctx + " initializer call not a class: " + t)
    opi: int = imp_src_find_op(t)
    if opi > 0:
        lt: str = imp_src_type(t[:opi], cls_all, flds, ftys, imp_names,
                               imp_tys, mpn, mpa, lpn, lpa, ctx)
        rt: str = imp_src_type(t[opi + 1:], cls_all, flds, ftys, imp_names,
                               imp_tys, mpn, mpa, lpn, lpa, ctx)
        op: str = t[opi:opi + 1]
        if op == "+" and lt == "str" and rt == "str":
            return "str"
        if (lt in ("int", "bool")) and (rt in ("int", "bool")):
            return "int"
        fail("implicit field " + ctx + " binop types not modeled: " + t)
    fail("implicit field " + ctx + " initializer type not modeled: " + t)
    return ""


def imp_src_ann_type_safe(ann: str, cls_all: list[str]) -> str:
    # 局部变量注解的安全解码：不支持的形态返回 ""（只有该局部名参与隐式
    # 字段定型时才在 imp_src_type 里 fail-closed），不在这里报错。
    t: str = strip_ws(ann)
    if imp_src_ann_ok(t, cls_all):
        return t
    return ""


def imp_src_rhs_ty_safe(rhs: str, cls_all: list[str], flds: list[str],
                        ftys: list[str], imp_names: list[str],
                        imp_tys: list[str], mpn: list[str], mpa: list[str],
                        lpn: list[str], lpa: list[str]) -> str:
    # 局部名赋值的静态类型（最小文本推断；推不出返回 ""，不报错）。
    t: str = strip_ws(rhs)
    if not t:
        return ""
    if t in ("True", "False"):
        return "bool"
    if t == "None":
        return ""
    c0: str = t[0]
    if c0 == chr(34) or c0 == chr(39):
        return "str"
    if len(t) > 1 and c0 == "f":
        c1: str = t[1]
        if c1 == chr(34) or c1 == chr(39):
            return "str"
    if c0 == "[":
        return "list[int]"
    if c0 == "{":
        return "dict[str, int]"
    if len(t) > 5 and t.startswith("self."):
        at: str = t[5:]
        if imp_src_ident_ok(at):
            ty0: str = imp_src_lookup(at, flds, ftys, imp_names, imp_tys,
                                     mpn, mpa, lpn, lpa)
            if len(ty0) > 0 and ty0[0] == "@":
                return imp_src_ann_type_safe(ty0[1:], cls_all)
            return ty0
        return ""
    ok: bool = True
    j: int = 0
    while j < len(t):
        c: str = t[j]
        if c < "0" or c > "9":
            if not (j == 0 and c == "-"):
                ok = False
        j += 1
    if ok:
        return "int"
    if imp_src_ident_ok(t):
        ty1: str = imp_src_lookup(t, flds, ftys, imp_names, imp_tys, mpn,
                                  mpa, lpn, lpa)
        if len(ty1) > 0 and ty1[0] == "@":
            return imp_src_ann_type_safe(ty1[1:], cls_all)
        return ty1
    # 顶层二元运算：数值 → int，str + str → str（推不出返回 ""）。
    opi: int = imp_src_find_op(t)
    if opi > 0:
        lt: str = imp_src_rhs_ty_safe(t[:opi], cls_all, flds, ftys, imp_names,
                                      imp_tys, mpn, mpa, lpn, lpa)
        rt: str = imp_src_rhs_ty_safe(t[opi + 1:], cls_all, flds, ftys,
                                      imp_names, imp_tys, mpn, mpa, lpn, lpa)
        op: str = t[opi:opi + 1]
        if op == "+" and lt == "str" and rt == "str":
            return "str"
        if (lt in ("int", "bool")) and (rt in ("int", "bool")):
            return "int"
        return ""
    return ""


def imp_src_local_add(lpn: list[str], lpa: list[str], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(lpn):
        if lpn[i] == nm:
            if lpa[i] != ty:
                lpa[i] = ""
            return
        i += 1
    lpn.append(nm)
    lpa.append(ty)


def imp_src_local_line(rest2: str, cls_all: list[str], flds: list[str],
                       ftys: list[str], imp_names: list[str],
                       imp_tys: list[str], mpn: list[str], mpa: list[str],
                       lpn: list[str], lpa: list[str]) -> None:
    # G21：方法体局部名类型（供 self.x = 局部名 的文本扫描定型）。
    e: int = find_sub(rest2, "=")
    if e <= 0:
        return
    if e + 1 < len(rest2) and rest2[e + 1] == "=":
        return
    raw: str = strip_ws(rest2[0:e])
    cp: int = find_sub(raw, ":")
    lhs: str = raw
    annt: str = ""
    if cp >= 0:
        lhs = strip_ws(raw[:cp])
        annt = strip_ws(raw[cp + 1:])
    if not imp_src_ident_ok(lhs):
        return
    ty: str = ""
    if len(annt) > 0:
        ty = imp_src_ann_type_safe(annt, cls_all)
    else:
        ty = imp_src_rhs_ty_safe(strip_ws(rest2[e + 1:]), cls_all, flds,
                                 ftys, imp_names, imp_tys, mpn, mpa, lpn,
                                 lpa)
    imp_src_local_add(lpn, lpa, lhs, ty)


def imp_src_params(sigline: str, mpn: list[str], mpa: list[str]) -> None:
    p: int = find_sub(sigline, "(")
    if p < 0:
        return
    depth: int = 0
    e: int = len(sigline)
    q: int = p
    while q < len(sigline):
        c: str = sigline[q]
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                e = q
                break
        q += 1
    inner: str = sigline[p + 1:e]
    parts: list[str] = []
    cur: str = ""
    depth2: int = 0
    k: int = 0
    while k < len(inner):
        c2: str = inner[k]
        if c2 in ("(", "[", "{"):
            depth2 += 1
        elif c2 in (")", "]", "}"):
            depth2 -= 1
        if c2 == "," and depth2 == 0:
            parts.append(strip_ws(cur))
            cur = ""
        else:
            cur += c2
        k += 1
    if strip_ws(cur) != "":
        parts.append(strip_ws(cur))
    i: int = 0
    while i < len(parts):
        pt: str = parts[i]
        cp: int = find_sub(pt, ":")
        if cp > 0:
            mpn.append(strip_ws(pt[:cp]))
            mpa.append(strip_ws(pt[cp + 1:]))
        i += 1




def imp_src_ann_type(ann: str, cls_all: list[str], ctx: str) -> str:
    t: str = strip_ws(ann)
    if t in ("int", "bool", "str", "float"):
        return t
    if t.startswith("list[") or t.startswith("dict[") or t.startswith("tuple["):
        return t
    for item in cls_all:
        if item == t:
            return t
    fail("implicit field " + ctx + " annotation not modeled: " + t)
    return ""


def imp_src_add(imp_names: list[str], imp_tys: list[str], imp_hint: list[int],
                imp_seq: list[int], nm: str, ty: str) -> None:
    i: int = 0
    while i < len(imp_names):
        if imp_names[i] == nm:
            if imp_tys[i] != ty:
                imp_hint[i] = 0
            return
        i += 1
    imp_names.append(nm)
    imp_tys.append(ty)
    imp_hint.append(1)
    imp_seq.append(len(imp_names) - 1)


def imp_src_scan_line(rest2: str, flds: list[str], ftys: list[str],
                      mths: list[str], cls_all: list[str],
                      imp_names: list[str], imp_tys: list[str],
                      imp_hint: list[int], imp_seq: list[int],
                      mpn: list[str], mpa: list[str],
                      lpn: list[str], lpa: list[str]) -> None:
    if not rest2.startswith("self."):
        imp_src_local_line(rest2, cls_all, flds, ftys, imp_names, imp_tys,
                           mpn, mpa, lpn, lpa)
        return
    e: int = find_sub(rest2, "=")
    if e <= 0:
        return
    if e + 1 < len(rest2) and rest2[e + 1] == "=":
        return
    raw: str = strip_ws(rest2[0:e])
    cp: int = find_sub(raw, ":")
    lhs: str = raw
    annt: str = ""
    if cp >= 0:
        lhs = strip_ws(raw[:cp])
        annt = strip_ws(raw[cp + 1:])
    if len(lhs) < 6:
        return
    last: str = lhs[len(lhs) - 1]
    if last in ("+", "-", "*", "/", "%"):
        return
    if last in ("&", "|", "^", "<"):
        return
    if lhs[0:5] != "self.":
        return
    nm: str = strip_ws(lhs[5:])
    if not nm:
        return
    i: int = 0
    while i < len(nm):
        c: str = nm[i]
        if not ((c >= "a" and c <= "z") or (c >= "A" and c <= "Z") or
                (c >= "0" and c <= "9") or c == "_"):
            return
        i += 1
    i = 0
    while i < len(flds):
        if flds[i] == nm:
            return
        i += 1
    i = 0
    while i < len(mths):
        if mths[i] == nm:
            return
        i += 1
    rhs: str = strip_ws(rest2[e + 1:])
    ctx: str = "implicit field ." + nm
    ty: str = ""
    if len(annt) > 0:
        ty = imp_src_ann_type(annt, cls_all, ctx)
    else:
        ty = imp_src_type(rhs, cls_all, flds, ftys, imp_names, imp_tys,
                          mpn, mpa, lpn, lpa, ctx)
    imp_src_add(imp_names, imp_tys, imp_hint, imp_seq, nm, ty)


def imp_src_external(lines: list[str], nm: str) -> bool:
    pat: str = "." + nm
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        p: int = find_sub(ln, pat)
        while p >= 0:
            q: int = p + len(pat)
            while q < len(ln) and (ln[q] == " " or ln[q] == "\t"):
                q += 1
            if q < len(ln) and ln[q] == "=":
                eq2: bool = False
                if q + 1 < len(ln) and ln[q + 1] == "=":
                    eq2 = True
                if not eq2:
                    is_self: bool = False
                    if p >= 4 and ln[p - 4:p] == "self":
                        is_self = True
                    if not is_self:
                        return True
            p = find_sub_from(ln, pat, p + 1)
        i += 1
    return False


def imp_src_sort(ns: list[str]) -> list[str]:
    out: list[str] = []
    i: int = 0
    while i < len(ns):
        j: int = 0
        while j < len(out) and out[j] < ns[i]:
            j += 1
        out.append("")
        k: int = len(out) - 1
        while k > j:
            out[k] = out[k - 1]
            k -= 1
        out[j] = ns[i]
        i += 1
    return out


def mark_live_bits(curw: list[int], live_first: list[int], live_last: list[int], p: int) -> None:
    # T-SPEED：位图里置位的 vreg 逐个更新 live interval（与逐 vreg 扫描同值）。
    w: int = 0
    while w < len(curw):
        cw: int = curw[w]
        if cw != 0:
            base: int = w << 5
            bit: int = 0
            while bit < 32:
                if (cw & (1 << bit)) != 0:
                    vv: int = base + bit
                    if p < live_first[vv]:
                        live_first[vv] = p
                    if p > live_last[vv]:
                        live_last[vv] = p
                bit += 1
        w += 1


def build_mop_cache(f: Func) -> None:
    # Materialize shared spill homes and named operands after frame layout.
    unit: MachineFunction = f.machine
    homes: list[MachineOperand] = []
    for index in range(f.n_vreg_slots):
        homes.append(MachineOperand("spill", index, "%rsp", f.out_bytes + 8 * (f.n_named + index)))
    for home in f.vreg_slot:
        unit.vregs.append(homes[home])
    for s in range(f.n_named):
        if f.is_gen == 1:
            unit.slots.append(MachineOperand("generator", s, "%r15", 8 * (10 + s)))
        elif f.slot_reg[s] != "":
            unit.slots.append(machine_register(f.slot_reg[s]))
        else:
            unit.slots.append(MachineOperand("local", s, "%rsp", f.out_bytes + 8 * s))
    for tag in range(f.n_tag_words):
        offset: int = f.out_bytes + 8 * (f.n_named + f.n_vreg_slots + tag)
        unit.tags.append(MachineOperand("tag", tag, "%rsp", offset))


def dyn_boxed_call(m: Module, fidx: int, dst: int) -> bool:
    # 该间接调用点是否把 float 实参装箱（lower 交接表；纯 IR 模式为空）。
    key: str = str(fidx) + ":" + str(dst)
    i: int = 0
    while i < len(m.dyn_box_sites):
        if m.dyn_box_sites[i] == key:
            return True
        i += 1
    return False
