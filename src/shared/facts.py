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
        self.factory: list[int] = []
        self.vtable: list[int] = []
        self.vtable_ext: list[str] = []
        self.ext_bases: list[BaseSymbols] = []
        self.mro: list[int] = []
        self.base_cid: int = -1
        self.dyn_meta: int = 0
        self.needs_dict: int = 0
        self.slot_names: list[str] = []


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
    dst.vregs.append(target)
    dst.maybe_ptr.append(ptr)
    dst.nonnegative.append(nn)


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
