# Values crossing the lowering boundary. No AST nodes, mutable symbol-table
# entries, driver imports or target instructions. The producer fills these
# once; optimization and code generation treat the base facts as read-only.
class BaseSymbols:
    def __init__(self, qual: str, vtable: str, offsets: str) -> None:
        self.qual: str = qual
        self.vtable: str = vtable
        self.offsets: str = offsets


class ClassLayout:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.field_count: int = 0
        self.field_tys: list[str] = []
        self.own_fields: list[str] = []
        self.own_field_tys: list[str] = []
        self.pre_field_n: int = 0
        self.methods: list[str] = []
        self.method_meta: list[list[int]] = []
        self.method_kinds: list[int] = []
        self.method_slots: list[int] = []
        self.factory: list[int] = []
        self.vtable: list[int] = []
        self.vtable_ext: list[str] = []
        self.ext_bases: list[BaseSymbols] = []
        self.mro: list[int] = []
        self.base_cid: int = -1
        self.dyn_meta: int = 0
        self.needs_dict: int = 0
        self.slot_names: list[str] = []
        # Positive source evidence: the ClassDef has no explicit bases,
        # class keywords or decorators and was not synthesized.
        self.plain_base_free: bool = False


class FrameFacts:
    def __init__(self) -> None:
        self.owned: list[int] = []
        self.unknown: list[int] = []
        self.maybe_ptr: list[int] = []
        self.nonnegative: list[int] = []


class InlineFacts:
    # Append-only tail relative to the original FrameFacts. Both bit vectors
    # use the same (possibly sparse) absolute register numbers.
    def __init__(self) -> None:
        self.owned: list[int] = []
        self.unknown: list[int] = []
        self.vregs: list[int] = []
        self.maybe_ptr: list[int] = []
        self.nonnegative: list[int] = []


def append_inline_slot(dst: InlineFacts, owned: int, unknown: int) -> None:
    # Single write point for the slot-aligned inline fact vectors.
    dst.owned.append(owned)
    dst.unknown.append(unknown)


def append_inline_vreg(dst: InlineFacts, target: int, maybe_ptr: int, nonnegative: int) -> None:
    # Single write point for the vreg-aligned inline fact vectors.
    dst.vregs.append(target)
    dst.maybe_ptr.append(maybe_ptr)
    dst.nonnegative.append(nonnegative)


def check_inline_facts(dst: InlineFacts) -> None:
    if len(dst.owned) != len(dst.unknown):
        raise ValueError("InlineFacts: owned/unknown length mismatch")
    if len(dst.vregs) != len(dst.maybe_ptr) or len(dst.vregs) != len(dst.nonnegative):
        raise ValueError("InlineFacts: vregs/maybe_ptr/nonnegative length mismatch")


# Shared indexable container descriptor table (consumed by opt/bce, opt/ilv, opt/vbounds, opt/lptr).
# Kind codes: 0=list, 1=tuple, 2=buffer[float], 3=buffer[int], 4=bytes, -1=unsupported.
IDX_LIST: int = 0
IDX_TUPLE: int = 1
IDX_BUF_F64: int = 2
IDX_BUF_I64: int = 3
IDX_BYTES: int = 4


def idx_container_kind(t: str) -> int:
    if t.find(" | ") >= 0:
        return -1
    if t == "list" or (len(t) >= 5 and t[0] == "l" and t.startswith("list[")):
        return IDX_LIST
    if t == "tuple" or (len(t) >= 6 and t[0] == "t" and t.startswith("tuple[")):
        return IDX_TUPLE
    if t == "buffer[float]":
        return IDX_BUF_F64
    if t == "buffer[int]" or t == "buffer[i32]":
        return IDX_BUF_I64
    if t == "bytes":
        return IDX_BYTES
    return -1


def idx_is_list_or_tuple(t: str) -> bool:
    k: int = idx_container_kind(t)
    return k == IDX_LIST or k == IDX_TUPLE


def idx_bptr_kind(t: str) -> int:
    k: int = idx_container_kind(t)
    if k == IDX_BUF_F64:
        return 0
    if k == IDX_BUF_I64:
        return 1
    if k == IDX_BYTES:
        return 2
    return -1


def idx_container_data_off(k: int) -> int:
    if k == IDX_LIST or k == IDX_TUPLE:
        return 16
    if k == IDX_BUF_F64 or k == IDX_BUF_I64:
        return 8
    if k == IDX_BYTES:
        return 24
    return -1


def idx_container_len_off(k: int) -> int:
    if k == IDX_LIST or k == IDX_TUPLE:
        return 0
    if k == IDX_BUF_F64 or k == IDX_BUF_I64:
        return 16
    if k == IDX_BYTES:
        return 8
    return -1


def idx_container_elem_width(k: int) -> int:
    if k == IDX_BUF_I64:
        return 4
    if k == IDX_BYTES:
        return 1
    if k == IDX_LIST or k == IDX_TUPLE or k == IDX_BUF_F64:
        return 8
    return -1


def frame_record_vreg_traits(frame: FrameFacts, maybe_ptr: int, nonnegative: int) -> None:
    # Single write point for the vreg-aligned FrameFacts trait vectors.
    frame.maybe_ptr.append(maybe_ptr)
    frame.nonnegative.append(nonnegative)


def check_frame_facts(frame: FrameFacts) -> None:
    if len(frame.maybe_ptr) != len(frame.nonnegative):
        raise ValueError("FrameFacts: maybe_ptr/nonnegative length mismatch")


def inline_copy_vreg(dst: InlineFacts, target: int, src: InlineFacts, base: FrameFacts, v: int) -> None:
    # A cloned callee may itself contain an earlier inline expansion.
    ptr: int = base.maybe_ptr[v] if v < len(base.maybe_ptr) else 0
    nn: int = base.nonnegative[v] if v < len(base.nonnegative) else 0
    for i in range(len(src.vregs)):
        if src.vregs[i] == v:
            ptr = src.maybe_ptr[i]
            if src.nonnegative[i] == 1:
                nn = 1
            break
    append_inline_vreg(dst, target, ptr, nn)


class EmissionPolicy:
    # Only unoptimized canonical serialization requires the locked seed format.
    # Selected once per request; lowering and backend read contracts instead of guessing from opt level.
    def __init__(self, seed_format: bool) -> None:
        current: bool = not seed_format
        self.single_evaluation: bool = current
        self.dynamic_values: bool = current
        self.owned_temporaries: bool = current
        self.call_binding: bool = current
        self.scoped_imports: bool = current
        self.iterator_protocol: bool = current
        self.generator_protocol: bool = current
        self.numeric_protocol: bool = current
        self.modern_frames: bool = current
        # Canonical serialization keeps only __name__/__file__; normal builds emit full module metadata globals.
        self.module_metadata: bool = current
        # Scalar targets cannot represent optional/runtime-path metadata; prove unused before lowering.
        self.scalar_profile: bool = False
        # Keep canonical assembly free of runtime diagnostic hooks.
        self.canonical_serialization: bool = False
        # Source line of an inference failure before lower_finish, used for diagnostic spans.
        self.fail_line: int = 0



EXC_TYPE_NAMES: list[str] = BUILTIN_EXCEPTIONS

def u_utf8(s: str) -> list[int]:
    # Encode strings as raw bytes (s.encode()) to match asm_func.u_utf8,
    # preserving non-UTF-8 raw bytes from bytes literals.
    out: list[int] = []
    bv: bytes = s.encode()
    i: int = 0
    while i < len(bv):
        out.append(bv[i])
        i += 1
    return out

def extern_global_name(nm: str) -> int:
    # Cross-module extern globals appear in IR text in two debug-name forms:
    # module members as `mod.member`, and module class ctors as
    # `pyadamas$<enc(mod)>$v$0$n$<Cls>`. Storage and GC roots belong to the defining module.
    if len(nm) >= 9 and nm.startswith("pyadamas$"):
        return 1
    if nm.find(".") >= 0:
        return 1
    return 0

def inl_unk_fix(frame: FrameFacts, unk: list[int]) -> None:
    # Exact callee.slot_unknown pool handed off by lowering for inlining;
    # text heuristics cannot recover slots that started unknown and were later promoted.
    # Covers only the base slot prefix emitted during lowering.
    ov: list[int] = frame.unknown
    i: int = 0
    while i < len(ov) and i < len(unk):
        unk[i] = ov[i]
        i += 1


class TargetFacts:
    # Per-request language and C layout facts, independent of host tools.
    def __init__(self) -> None:
        self.long_bits: int = 64
        self.os_name: str = "linux"
        self.zero_cost_eh: bool = True
        self.runtime_profile: str = "full"


class LowerOptions:
    # Frozen by convention before semantic analysis. No environment reads in passes.
    def __init__(self) -> None:
        self.level: int = 0
        self.target: TargetFacts = TargetFacts()
        self.stdlib: str = ""
        self.exit_elide: bool = False
        self.list_suffix: bool = True
        # Logical module name -> lock-verified absolute source path (empty falls back to path search).
        self.module_map: dict[str, str] = {}


class ModuleIdentity:
    def __init__(self, name: str) -> None:
        # The empty driver name selects the program entry. A library called
        # __main__ must still get its own init/ready pair.
        self.entry: int = 1 if name == "" else 0
        self.runtime_name: str = "__main__" if name == "" else name
        self.label: str = "__pa_main" if name == "" else "__pa_init"
        self.return_type: str = "int" if name == "" else "None"


class LoweringFacts:
    def __init__(self) -> None:
        self.type_tags: int = 0
        self.has_callback: int = 0
        self.language_gaps: int = 0
        self.classes: list[ClassLayout] = []
        self.plain_class_fields: list[list[str]] = []
        self.aliases: list[str] = []
        self.imported_classes: list[str] = []
        self.structs: list[str] = []
        self.imports: list[str] = []
        self.extern_vars: list[str] = []
        self.dyn_box_sites: list[str] = []
        self.gen_flags: list[int] = []
        self.vreg_sizes: list[int] = []
        self.handlers: list[int] = []
        self.env_slots: list[int] = []
        self.cells: list[int] = []
        self.frames: list[FrameFacts] = []
