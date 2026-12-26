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


class EmissionPolicy:
    # 仅未优化的规范序列化需要锁定种子的旧表示。每个编译请求选择一次，
    # lower 和后端只读取各自关心的契约，不能再从优化级别推测语言语义。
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
        # 规范序列化锁定 R89 全局表（仅 __name__/__file__）；正常构建才注入模块元数据全局。
        self.module_metadata: bool = current
        # canonical 汇编输出保持既定优化形状；新的运行期诊断不注入这条旧序列化路径。
        self.canonical_serialization: bool = False
        # 推断阶段（lower_finish 之前）失败时的源码行，供诊断 span 定位。
        self.fail_line: int = 0



EXC_TYPE_NAMES: list[str] = BUILTIN_EXCEPTIONS

def u_utf8(s: str) -> list[int]:
    # T-COV B05：按**字节**取串（s.encode()）—— 与 asm_func.u_utf8 同口径
    # （正常 UTF-8 串/名字结果不变；bytes 字面量的非 UTF-8 原始字节也精确）。
    out: list[int] = []
    bv: bytes = s.encode()
    i: int = 0
    while i < len(bv):
        out.append(bv[i])
        i += 1
    return out

def extern_global_name(nm: str) -> int:
    # 跨模块 extern 全局（stage0 IRGlobal.external）在 selfhost IR 文本里的两种
    # debug 名：纯 Python 模块成员 `mod.member`；模块类 ctor 符号
    # `pyadamas$<enc(mod)>$v$0$n$<Cls>`（stage0 extern_global 的 debug 名
    # 就是符号本身）。这些全局的存储/GC 根属于对方模块。
    if len(nm) >= 9 and nm.startswith("pyadamas$"):
        return 1
    if nm.find(".") >= 0:
        return 1
    return 0

def inl_unk_fix(frame: FrameFacts, unk: list[int]) -> None:
    # M4：inline 的 callee.slot_unknown 取 lower 交出的精确池（stage0
    # inline_at 把 callee.slot_unknown 随槽拷进调用方；文本启发式看不出
    # 「曾 unknown 后升级」的历史位）。只覆盖 lower 期基础槽前缀。
    ov: list[int] = frame.unknown
    i: int = 0
    while i < len(ov) and i < len(unk):
        unk[i] = ov[i]
        i += 1


class LowerOptions:
    # Frozen by convention before semantic analysis. No environment reads in passes.
    def __init__(self) -> None:
        self.level: int = 0
        self.win64: int = 0
        self.stdlib: str = ""
        self.exit_elide: bool = False
        self.list_suffix: bool = True
        # P0 包管理：逻辑模块名 -> 锁校验后的绝对源文件路径（空 = legacy 路径搜索）。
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
