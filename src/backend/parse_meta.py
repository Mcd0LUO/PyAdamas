# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Backend entry: IR text -> x86-64 GNU assembly.
#
# Input: IR dump + source path. Output: GNU as assembly on stdout.
# Unsupported constructs exit 2 rather than emitting wrong assembly.
#
from dataclasses import dataclass
import sys

ENTRY_SYM: str = "pyadamas$_1_1entry_1_1$v$0"


# Stable native public declarations. Never append
# program types here: those belong to a single TargetTypes instance.
CLASS_TYPE_NAMES: list[str] = NAT_IR_TYS


class TargetTypes:
    def __init__(self) -> None:
        self.tagged: int = 0
        self.boxed_optionals: bool = True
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
        # Offline PGO config/profile loaded once in bind_output_plan_target.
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
    spec: TargetSpec = target_spec(target)
    plan.target = spec.name
    plan.abi = spec.abi
    # Environment settings are fixed at binding, not on first use in a process.
    if plan.opt2 == 1:
        plan.linear_ra = 1 if os.getenv("PYADAMAS_NO_RA") == None else 0
        plan.caller_ra = 1 if os.getenv("PYADAMAS_RA_CALLER") == "1" else 0
        plan.slot_alias = 0 if os.getenv("PYADAMAS_RA_SLOTALIAS") == "0" else plan.linear_ra
    pgo_configure(plan, spec.name)


def target_has_class(types: TargetTypes, name: str) -> bool:
    if name in types.local or name in types.imported:
        return True
    return False


def target_bind_facts(types: TargetTypes, facts: LoweringFacts) -> None:
    types.tagged = facts.type_tags
    types.aliases = facts.aliases
    types.imported = facts.imported_classes
    types.structs = facts.structs

# x86-64 SysV callee-saved promotion pool.
SLOT_REGS: list[str] = ["%rbx", "%r12", "%r13", "%r14", "%r15", "%rbp"]
MAX_SLOT_REGS: int = 6
# SysV integer argument registers.
ARG_REGS: list[str] = ["%rdi", "%rsi", "%rdx", "%rcx", "%r8", "%r9"]
SYSV_FP_ARGS: int = 8
BIG: int = 1 << 60
# Negative sentinel outside ordinary constants; cdef_known distinguishes valid values.
CDEF_UNKNOWN: int = -(1 << 62)
# 32-bit word mask for liveness bitsets (avoids 1<<63 overflow).
FULL32: int = 0xFFFFFFFF
# Cached %fs TLS symbol text constants.
TLS_TEMP_LEN: str = "%fs:temp_len@tpoff"
TLS_TEMP_CAP: str = "%fs:temp_cap@tpoff"
TLS_TEMP_STACK: str = "%fs:temp_stack@tpoff"
TLS_PTAG_IN: str = "%fs:pa_ptag_in@tpoff"
TLS_PTAG_LEN: str = "%fs:pa_ptag_len@tpoff"

# BinKind operator codes matching ops.h order.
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

# UnKind operator codes (Neg/Pos/BitNot/Not).
UN_NEG: int = 0
UN_POS: int = 1
UN_BITNOT: int = 2
UN_NOT: int = 3

# Strength-reduction divisor mode codes.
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
    # Inlined source function index (-1 = current function).
    # Explicitly initialized because dataclass field defaults only accept literals.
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
        self.nv: int = 0
        self.vec_eh: int = -1  # computed only on the final, immutable block graph
        self.slot_addressed: set[int] = set()
        self.slot_addressed_ready: bool = False
        self.vtypes: list[str] = []
        # const.str vreg text and UTF-8 byte length (-1 = non-const.str).
        self.cstr_txt: list[str] = []
        self.cstr_len: list[int] = []
        self.use_count: list[int] = []
        self.cross_block: list[int] = []
        self.def_count: list[int] = []
        self.def_pos: list[int] = []
        self.def_block: list[int] = []
        # Unique const.int definition value (for wide power-of-two div_const).
        self.cdef_val: list[int] = []
        self.cdef_known: list[int] = []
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
        self.self_chk_body: str = ""
        self.n_vreg_slots: int = 0
        # One selected program per function, including its final physical homes.
        self.machine: MachineFunction = MachineFunction()
        self.gimm_val: list[int] = []
        # Remaining intra-block temp regs (%r8/%r9 subset) after cross-block vreg promotion.
        self.o2_block_pool: list[str] = []
        # -O2 register promotion map (vreg -> register name; empty = stack slot).
        self.o2_vreg_reg: list[str] = []
        self.slot_reg: list[str] = []
        self.n_saved: int = 0
        # Block emission order plan (empty = IR order); layout_next[b] is next emitted block (-1 = end).
        self.layout_order: list[int] = []
        self.layout_next: list[int] = []
        self.layout_hot_body: list[int] = []
        self.loop_depth: list[int] = []
        self.layout_backedge: list[int] = []
        self.layout_raw_lh: list[int] = []
        # Parameter entry ABI register pinning map (slot -> reg; empty = unpinned).
        self.pin_entry: list[str] = []
        # -O2 promoted float slot indices and per-instruction live-after masks (bit j = fp_slots[j]).
        self.fp_slots: list[int] = []
        self.fp_masks: list[list[int]] = []
        self.saved_xmms: list[str] = []
        self.xmm_save_off: int = 0
        # Raw list data pointer bases extracted by list_data_ptr.
        self.raw_base: list[int] = []
        # Resume function (gen frame ABI: %r15 heap frame base, slots at 8*(10+s)(%r15)).
        self.is_gen: int = 0
        # Inherited gc_scan_slot_ set from preceding non-generator function (see can_fuse).
        self.gc_scan_slots: list[int] = []
        # Generator/coroutine creation wrapper (no owned slots or GC frame record).
        self.is_gen_wrapper: int = 0
        self.saved_regs: list[str] = []
        self.loop_header: list[int] = []
        self.self_rec: int = 0
        self.out_bytes: int = 0
        self.pad: int = 0
        self.bytes: int = 0
        # Non-negative bits for vregs (gates unsigned mulhi fast path for constant divisors).
        self.nn: list[int] = []
        # Hidden env slot for heap closures (loaded from %r10 on entry; inferred from func.code).
        self.has_env: int = 0
        self.env_slot: int = -1
        # Frame record metadata (6-word header: prev/n/temp_start/words/bitmap/CFA).
        self.locals: int = 0
        self.rec_words: int = 0
        self.owned: list[int] = []
        self.owned_unknown: list[int] = []
        self.scan: list[int] = []
        self.scan_words: int = 0
        self.scan_mask: list[int] = []
        self.rec_entries: int = 0
        # Shadow tag words for unknown vregs/slots (empty when disabled).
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
        # Global type text from IR dump (needed for big detection).
        self.global_tys: list[str] = []
        # Per-module import symbols, indexed by import.module.
        self.imports: list[str] = []
        # Per-function handler facts, absent for standalone text assembly.
        # Setjmp functions skip hazard checks in pure-IR mode.
        self.handler_flags: list[int] = []
        # Indirect calls boxing float arguments, identified by
        # Keyed as "<fidx>:<dst_vreg>".
        self.dyn_box_sites: list[str] = []
        # Cross-function gc_scan_slot_ residual set.
        self.gc_scan_slots: list[int] = []
        # Generator descriptors and per-function flags from the lowered module.
        # Generator table entries and per-function resume flags (empty in pure-IR mode -> fail closed).
        self.gen_meta: list[str] = []
        self.gen_flags: list[int] = []
        # Parsed generator metadata indexed by gen.new index; gen_kinds holds [slot, kind, ...].
        self.gen_n_slots: list[int] = []
        self.gen_resume: list[int] = []
        self.gen_fk: list[int] = []
        self.gen_kinds: list[list[int]] = []
        self.funcs: list[Func] = funcs
        # C extern global table entries: "<symbol>|<kind_letter>".
        self.extern_vars: list[str] = []
        self.srcpath: str = ""
        self.defnames: list[str] = []
        self.deflines: list[int] = []
        # Class metadata reconstructed from IR class lines and source declarations.
        self.layouts: list[ClassLayout] = []
        self.cls_names: list[str] = plan.types.local
        self.cls_nfields: list[int] = []
        self.cls_dict_off: list[int] = []
        self.cls_vtables: list[list[int]] = []
        self.cls_quals: list[str] = []
        self.cls_ids: list[int] = []
        self.cls_own: list[list[int]] = []
        # Single-inheritance MRO chain (self + bases).
        self.cls_mro: list[list[int]] = []
        self.cls_named: list[int] = []
        self.ns_names: list[list[str]] = []
        self.ns_slots: list[list[int]] = []
        # Named-slot flags (bit0 float arg, bit1 float ret, bit5 not dynamically callable) and float mask.
        self.ns_flags: list[list[int]] = []
        self.ns_min: list[list[int]] = []
        self.ns_max: list[list[int]] = []
        self.nf_names: list[list[str]] = []
        self.nf_offs: list[list[int]] = []
        # Class field heap bitmap (1 = known heap pointer).
        self.cls_field_heap: list[list[int]] = []
        self.cls_has_dtor: list[int] = []
        # Dunder vtable slot table [__eq__, __lt__, __hash__, __del__, __str__, __repr__] (-1 = absent).
        self.cls_dun: list[list[int]] = []
        # True if any class defines __del__ (emits strong pa_has_del_classes symbol).
        self.has_del_class: int = 0
        self.has_named_classes: int = 0
        # Shadow tag gating (-1 = unanalyzed).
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


class EmissionStep:
    # Optional per-state trace. One step can consume several selected rows.
    def __init__(self, fi: int, bi: int, pos: int, ins: Inst) -> None:
        self.function: int = fi
        self.block: int = bi
        self.start: int = pos
        self.stop: int = pos
        self.line: int = ins.line
        self.origin: int = ins.origin
        self.calls: list[str] = []
        self.spill_masks: list[int] = []
        self.jumps: list[str] = []
        self.fallthrough: int = -1


class EmitState:
    def __init__(self, nv: int) -> None:
        self.abi: TargetABI = ABI_SYSV
        self.out: list[str] = []
        self.cold_out: list[str] = []
        self.cold_active: int = 0
        self.cold_saved_rax: int = -1
        self.cold_saved_cmt: int = -1
        self.trace_steps: bool = False
        self.in_step: bool = False
        self.steps: list[EmissionStep] = []
        # Installed for the duration of a block with promoted FP slots.
        self.fp_owner: list[Func] = []
        self.rax_store_end: int = -1
        self.rax_store_dst: str = ""
        self.comment_end: int = -1
        self.cur_block: int = -1
        # True if module maintains the live heap index (!disable_unknown_index).
        self.span_needs_index: int = 0
        self.unknown_index_on: int = 0
        self.relocate: int = 0
        self.parallel_eh: list[str] = []
        self.canonical_serialization: bool = False
        self.lc: list[int] = [0]
        self.dbgseq: list[int] = [0]
        # Per-function EH protection-region labels and LSDA plans.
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
        # Intra-block verified PaBuffer slots: encoded as slot*2 + is_int (cleared on block/call/store).
        self.buf_ok: list[int] = []
        # PYADAMAS_VECT_DBG guard/emission counters (zero when diagnostics are off).
        self.vect_dbg: int = 0
        self.vect_hits: int = 0
        self.vect_gated: int = 0
        self.vect_scalar: int = 0
        self.fpwin_hits: int = 0
        self.fpwin_pairs: int = 0
        self.fpwin_scalar: int = 0
        self.index_misses: list[IndexMiss] = []
        self.dst_loc: str = ""
        self.cur_pos: int = 0
        # Generation-stamped block-local state (increment gen per block instead of reallocating).
        self.gen: int = 1
        self.cur_insts: list[Inst] = []
        self.alias: list[str] = []
        self.alias_gen: list[int] = []
        self.alias_set: list[int] = []
        self.cv_gen: list[int] = []
        # Pre-formatted deferred constant immediates ("$N").
        self.cv_str: list[str] = []
        self.fu_gen: list[int] = []
        self.fu_pos: list[int] = []
        self.fu_built_gen: int = -1
        # C callback trampoline signature table keyed by "chunk|arg_pos|C_sym".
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


def cold_begin(st: EmitState, done: str) -> list[str]:
    if st.in_step:
        emit1(st, "jmp", done)
        st.cold_active = 0
        return st.out
    st.cold_saved_rax = st.rax_store_end
    st.cold_saved_cmt = st.comment_end
    st.cold_active = 1
    saved: list[str] = st.out
    st.out = st.cold_out
    return saved


def cold_end(st: EmitState, saved: list[str], done: str) -> None:
    if st.cold_active == 1:
        emit1(st, "jmp", done)
        st.out = saved
        st.rax_store_end = st.cold_saved_rax
        st.comment_end = st.cold_saved_cmt
        st.cold_active = 0
    emit(st, done + ":")


def new_state(nv: int) -> EmitState:
    return EmitState(nv)


def new_state_for_plan(nv: int, plan: OutputPlan) -> EmitState:
    st: EmitState = EmitState(nv)
    st.abi = plan.abi
    st.canonical_serialization = plan.policy.canonical_serialization
    vdbg: str = os.getenv("PYADAMAS_VECT_DBG") or ""
    if vdbg != "" and vdbg != "0":
        st.vect_dbg = 1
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
    # Read IR text with newline="" so CR inside quoted string constants is preserved.
    f = open(path, "r", newline="")
    t: str = f.read()
    f.close()
    return t


# Implicit field discovery via source scan (sorted typed fields, then first-write tail).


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
    # Sequential source scan of method local names.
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
    # Best-effort local annotation decode (returns "" when unsupported).
    t: str = strip_ws(ann)
    if imp_src_ann_ok(t, cls_all):
        return t
    return ""


def imp_src_rhs_ty_safe(rhs: str, cls_all: list[str], flds: list[str],
                        ftys: list[str], imp_names: list[str],
                        imp_tys: list[str], mpn: list[str], mpa: list[str],
                        lpn: list[str], lpa: list[str]) -> str:
    # Minimal text inference for local assignment types (returns "" when unknown).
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
    # Top-level binary op type: numeric -> int, str + str -> str, else "".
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
    # Method-body local name types for implicit field typing.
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
    # Update live intervals for every vreg bit set in the bitmap.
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
    # Whether an indirect call site boxes float args (empty in pure-IR mode).
    key: str = str(fidx) + ":" + str(dst)
    i: int = 0
    while i < len(m.dyn_box_sites):
        if m.dyn_box_sites[i] == key:
            return True
        i += 1
    return False
