# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# selfhost/lower.py -- AST to canonical -O0 IR text (bootstrap lowering path).
#
# Lower the AST subset from selfhost/parser.py into IR text matching the reference
# compiler's `ir -O0 <src>` byte for byte; selfhost/asm.py emits x86-64 assembly.
# Subset (int scalars; unsupported constructs fail closed with ValueError / exit 2):
#   module globals/top-level stmts/top-level defs; int/bool params and locals; return;
#   if/elif/else, while, for-range (1-2 args, top-level loop var is global), direct
#   calls to statically resolvable top-level defs, print(int), arithmetic/bitwise/
#   comparison ops, and/or short circuit, not/~, AugAssign.
# Byte-exact contract: each statement starts with one rc_mark vreg (deleted in int code
# -> vreg hole); while/for add a loop_mark hole; entry has a fn_mark hole (%0); local
# slot order = typecheck scope var iteration order (libstdc++ hash/bucket/list); IR
# line number = current statement line; def func.addr line = last body stmt line.

IR_INT: str = "int"
IR_BOOL: str = "bool"
IR_STR: str = "str"
IR_FLOAT: str = "float"
IR_NONE: str = "None"
IR_FILE: str = "file"
IR_EXC: str = "Exception"   # Flat exception value (IR type name of except-bound slots)
# time.struct_time: runtime value is a list of 9 ints (runtime/rt_time.c tm_to_tuple).
IR_STRUCT_TIME: str = "time.struct_time"
# os.stat_result: runtime value is a list of 10 ints (runtime/rt_os.c stat_fill).
IR_STAT_RESULT: str = "os.stat_result"

def lower_read_overrides(options: LowerOptions) -> bool:
    suffix = os.getenv("PYADAMAS_LIST_SUFFIX")
    if suffix != None:
        setting: str = suffix
        options.list_suffix = setting != "" and setting != "0"
    elide = os.getenv("PYADAMAS_EXIT_DEC_ELIDE")
    if elide == None:
        return False
    value: str = elide
    options.exit_elide = value != "0"
    return True


EXC_NAME_MAP: dict[str, int] = {}
for _exn in EXC_TYPE_NAMES:
    EXC_NAME_MAP[_exn] = 1

def is_exc_name(t: str) -> bool:
    return t in EXC_NAME_MAP

# Rich exception: static type of e.__cause__ (Exception | None).
IR_EXC_OPT: str = "Exception | None"

def is_exc_ty_text(scope_ctx: PyImportContext, t: str) -> bool:
    # Static exception type: flat Exception / builtin exc name / custom exc class name.
    if t == IR_EXC or is_exc_name(t):
        return True
    cix: int = cls_find(scope_ctx, t)
    if cix >= 0 and scope_ctx.registry.items[cix].is_exc == 1:
        return True
    return False

def is_exc_value_ty(scope_ctx: PyImportContext, t: str) -> bool:
    # Flat exception value (Exception / builtin exc name / flat custom exc class);
    # rich exception classes are real instances using normal class field/method access.
    if t == IR_EXC or is_exc_name(t):
        return True
    cix: int = cls_find(scope_ctx, t)
    if cix >= 0 and scope_ctx.registry.items[cix].is_exc == 1 and scope_ctx.registry.items[cix].rich == 0:
        return True
    return False

# Omitted slice bounds use the INT64_MIN sentinel (CPython None semantics are
# handled by runtime pa_str_slice). The i64 literal cannot negate the positive
# value directly (overflow), so use a constant expression.
INT64_MIN_V: int = -9223372036854775807 - 1

# murmur64A constant (two's-complement i64 form of 0xc6a4a7935bd1e995).
MUR_M: int = -4132994306676758123
MUR_SEED: int = 3339675911  # 0xc70f6907

# libstdc++ _Prime_rehash_policy prime table (this subset uses up to 13; beyond that fail closed).
PRIMES: list[int] = [2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37, 41, 43, 47, 53, 59,
                    61, 67, 71, 73, 79, 83, 89, 97, 103, 109, 113, 127, 137, 139,
                    149, 157, 167, 179, 193, 199, 211, 227, 241, 257, 277, 293, 313,
                    337, 359, 383, 409, 439, 467, 503, 541, 577, 613, 647, 691,
                    733, 797, 863, 929, 997, 1051, 1123, 1201, 1289, 1381, 1499,
                    1607, 1709, 1831, 1973, 2131, 2297, 2473, 2663, 2861, 3079,
                    3319, 3571, 3847, 4139, 4457, 4793, 5153, 5531, 5953, 6397,
                    6871, 7381, 7927, 8513, 9151, 9833, 10567, 11353, 12203,
                    13121, 14107, 15161, 16297, 17519, 18839, 20261, 21787, 23431]

# Runtime mirror of an imported base class.
class ExtBase:
    def __init__(self, mod: str, cls: str) -> None:
        self.mod: str = mod
        self.cls: str = cls
        self.qual: str = mod + "." + cls

# Declared class: own methods plus MRO-expanded dispatch tables.
class MethodFlags:
    def __init__(self, is_generator: bool, is_alias: bool) -> None:
        self.is_generator: bool = is_generator
        self.is_alias: bool = is_alias


METHOD_DECORATED: int = 9


class Cls:
    def __init__(self, cid: int, name: str) -> None:
        self.cid: int = cid
        self.sealed: bool = False
        self.field_index: BindingIndex = BindingIndex(0)
        self.method_index: BindingIndex = BindingIndex(0)
        self.resolved_index: BindingIndex = BindingIndex(0)
        self.abstract_methods: set[str] = set()
        self.name: str = name
        self.qual: str = ""
        self.dyn_meta: int = 0
        self.needs_dict: int = 0
        self.fields: list[str] = []
        self.field_tys: list[str] = []
        self.methods: list[str] = []
        self.body_plans: list[BodyPlan] = []
        self.method_defs: list[Node] = []
        self.method_pnames: list[list[str]] = []
        self.method_ptys: list[list[str]] = []
        self.method_rets: list[str] = []
        self.method_flags: list[MethodFlags] = []
        self.method_slots: list[int] = []
        self.method_fidx: list[int] = []
        # Per-own-method ABI param metadata without self:
        # [npos,nkw,hv,hk,default flags...] (method call_sig omits self).
        self.method_meta: list[list[int]] = []
        # Method kind (0 plain / 1 static / 2 classmethod / 3 property getter /
        # 4 property setter / 5 property deleter / 9 custom decorator chain).
        self.method_kinds: list[int] = []
        # Class-attr function value type after custom method decorators (same order
        # as methods; "" = no custom decorator). Used by trampolines and class-body eval.
        self.method_deco_tys: list[str] = []
        self.init_slot: int = -1
        self.init_fidx: int = -1
        self.ctor_fidx: int = -1
        self.init_pnames: list[str] = []
        self.init_ptys: list[str] = []
        self.init_meta: list[int] = []
        self.vtable: list[int] = []
        # Two-phase implicit-field scan state (write evidence -> empty-list type hole
        # backfill -> final layout). "" in imp_tys means element type hole pending backfill.
        self.imp_names: list[str] = []
        self.imp_tys: list[str] = []
        self.imp_hint: list[int] = []
        self.imp_seq: list[int] = []
        # Single inheritance and custom exceptions: base_cid = single base index (-1 =
        # none); is_exc = custom exception class; rich = exception with own fields/methods
        # (fail-closed for rich instances); own_n = own method count (methods[0:own_n]).
        self.base_cid: int = -1
        self.base_name: str = ""
        # Positive source evidence for object escape proofs.
        self.plain_base_free: bool = False
        # Base is an attribute-form module class (class X(configparser.ConfigParser)):
        # treat as empty base, but subclasses may exist so exclude from sealed decisions.
        self.modcls_base: int = 0
        # Full imported-base model: PM_C index, imported base chain (leaf to root),
        # and external impl symbol table parallel to vtable.
        self.modcls_base_ci: int = -1
        self.ext_bases: list[ExtBase] = []
        self.vtable_ext: list[str] = []
        self.init_pm_row: int = -1
        # Multiple inheritance: direct base cids (declaration order), full MRO ([self,...]),
        # layout base cid (first MRO base with fields; -1 = no prefix), and non-layout base
        # field block starts (blk_cids[k] own_fields begin at index blk_starts[k]).
        self.bases: list[int] = []
        self.mro: list[int] = []
        self.layout_base_cid: int = -1
        self.blk_cids: list[int] = []
        self.blk_starts: list[int] = []
        # Adjustor thunks for non-layout base vtable slots (shift self to that base's
        # field block start, then call the real impl); recorded in vtable-slot order so
        # single-inheritance subclasses can reuse them (same layout prefix and delta).
        self.thunk_slots: list[int] = []
        self.thunk_fidxs: list[int] = []
        self.thunk_targets: list[int] = []
        self.is_exc: int = 0
        self.rich: int = 0
        self.exc_parent: str = ""
        self.own_n: int = 0
        # Own explicit field count, recorded before implicit-field scanning; used at
        # layout finalization to strip the assembled base prefix and swap in the final base layout.
        self.own_field_n: int = 0
        # Base explicit fields prepended before implicit-field scanning (stripped at finalization).
        self.pre_field_n: int = 0
        # Own fields after layout finalization (no inherited prefix; asm class metadata field names).
        self.own_fields: list[str] = []
        self.own_field_tys: list[str] = []
        # Class-body evaluation (class attrs + field defaults).
        # own_defaults/own_default_nodes match own explicit fields in scan order
        # (i <-> ci.fields[ci.pre_field_n + i], still valid after layout finalization).
        self.own_defaults: list[int] = []
        self.own_default_nodes: list[Node] = []
        # Class attributes (unannotated assignments in class body): name / value type /
        # hidden global index (-1 = not created).
        self.class_attrs: list[str] = []
        self.class_attr_tys: list[str] = []
        self.class_attr_gis: list[int] = []
        # COW write flag for inherited class attrs (first external `Cls.attr = v` in a
        # subclass creates its own copy plus a flag global).
        self.cowed: dict[str, int] = {}
        # __match_args__ literal field names (empty = undeclared/non-literal, positional
        # patterns fail closed).
        self.match_args: list[str] = []
        # Enum semantics: is_enum = 1 when the base is `from enum import Enum`;
        # enum_members = member names (declaration order), enum_member_vals = matching int
        # literal values. Enum members are compiler-generated instances with name/value
        # fields, not plain class attrs.
        self.is_enum: int = 0
        self.enum_members: list[str] = []
        self.enum_member_vals: list[int] = []
        # Class-object value model: dec_nodes = class decorator expressions (applied
        # bottom-up at the class definition).
        self.dec_nodes: list[Node] = []
        self.need_class_obj: bool = True
        # Inherited method lookup table: resolved base entries + own overrides. lk_own
        # indexes the declaring class methods; lk_owner is the declaring class index
        # (used for direct calls).
        self.lk_names: list[str] = []
        self.lk_slots: list[int] = []
        self.lk_rets: list[str] = []
        self.lk_ptys: list[list[str]] = []
        self.lk_pnames: list[list[str]] = []
        self.lk_own: list[int] = []
        self.lk_owner: list[int] = []
        # Method kinds after inheritance expansion (same order as lk_names).
        self.lk_kinds: list[int] = []
        # Property table (name -> getter/setter/deleter method index; -1 = none). Indexes
        # refer to the declaring class methods; expansion carries the declaring class cid.
        self.prop_getters: dict[str, int] = {}
        self.prop_setters: dict[str, int] = {}
        self.prop_deleters: dict[str, int] = {}
        self.prop_getter_owners: dict[str, int] = {}
        self.prop_setter_owners: dict[str, int] = {}
        # Declaring class of property deleter (`del obj.p` emits vcall with the declaring class slot).
        self.prop_deleter_owners: dict[str, int] = {}

class ClassRegistry:
    # A name may occur in an annotation before its layout is available.
    def __init__(self) -> None:
        self.names: list[str] = []
        self.declared: set[str] = set()
        self.items: list[Cls] = []
        self.by_name: dict[str, int] = {}
        self.slots: list[str] = []
        self.slot_index: dict[str, int] = {}


def cls_find(scope_ctx: PyImportContext, name: str) -> int:
    return scope_ctx.registry.by_name.get(name, -1)


def slot_for(scope_ctx: PyImportContext, name: str) -> int:
    registry: ClassRegistry = scope_ctx.registry
    index: int = registry.slot_index.get(name, -1)
    if index < 0:
        index = len(registry.slots)
        registry.slots.append(name)
        registry.slot_index[name] = index
    return index


def slot_reserve(scope_ctx: PyImportContext, name: str, val: int) -> None:
    # Imported bases use their defining module's slot numbers. Keep gaps
    # reserved and resolve duplicate spellings to the first physical slot.
    registry: ClassRegistry = scope_ctx.registry
    while len(registry.slots) <= val:
        registry.slots.append(chr(1) + "resv" + str(len(registry.slots)))
    old: str = registry.slots[val]
    if old != name and not old.startswith(chr(1)):
        unsup("method slot " + str(val) + " conflict: " + old + " vs " + name)
    registry.slots[val] = name
    if registry.slot_index.get(name, val + 1) > val:
        registry.slot_index[name] = val


def cls_field_find(ci: Cls, name: str) -> int:
    return ci.field_index.lookup(ci.fields, name)


def cls_method_find(ci: Cls, name: str) -> int:
    return ci.method_index.lookup(ci.methods, name)


def cls_lk_find(ci: Cls, name: str) -> int:
    return ci.resolved_index.lookup(ci.lk_names, name)


def meth_kind_of_dec(decs: list[Node]) -> int:
    # Method decorator classification:
    # 0 plain / 1 static / 2 classmethod / 3 property getter / 4 setter /
    # 5 deleter / 9 custom decorator chain (unknown result).
    if not decs:
        return 0
    if len(decs) > 1:
        return 9
    d: Node = decs[0]
    if is_name_expr(d):
        dn: str = head_args(d.head)
        if dn == "staticmethod":
            return 1
        if dn == "classmethod":
            return 2
        if dn == "property":
            return 3
        return 9
    if is_attribute_expr(d):
        dn = d.head[11:len(d.head) - 1]
        if dn == "setter":
            return 4
        if dn == "deleter":
            return 5
        if dn == "getter":
            return 3
        return 9
    return 9

def cls_lk_kind(ci: Cls, name: str) -> int:
    # Method kind after inheritance expansion (-1 = no such method).
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return -1
    return ci.lk_kinds[i]

def cls_lk_ret(ci: Cls, name: str) -> str:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return ""
    return ci.lk_rets[i]

def cls_lk_ptys(ci: Cls, name: str) -> list[str]:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return []
    return ci.lk_ptys[i]

def cls_lk_pnames(ci: Cls, name: str) -> list[str]:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return []
    return ci.lk_pnames[i]

def cls_lk_slot(ci: Cls, name: str) -> int:
    i: int = cls_lk_find(ci, name)
    if i < 0:
        return -1
    return ci.lk_slots[i]

def cls_sealed(imports_ctx: PyImportContext, ci: Cls) -> bool:
    if ci.base_name != "" and (builtin_scalar_base(ci.base_name) or
                               enum_modcls_base(imports_ctx, ci.base_name) >= 0 or
                               ci.modcls_base == 1):
        return False
    return ci.sealed

def cls_build_lk(imports_ctx: PyImportContext, ci: Cls) -> None:
    # Inherited method lookup table (bases are already expanded in CLASSES order).
    # Multiple inheritance merges in MRO order (earlier MRO wins; bases include ancestors).
    # Property getter/setter/deleter do not enter the plain method table (they are not
    # callable methods; `obj.p` reads the getter slot, `obj.p = v` the setter slot).
    if ci.modcls_base_ci >= 0:
        pymodcls_lk_merge(imports_ctx, ci)
    km: int = 1
    while km < len(ci.mro):
        b: Cls = imports_ctx.registry.items[ci.mro[km]]
        # Property tables expand with inheritance (bases include ancestors; earlier MRO wins).
        for pk in b.prop_getters:
            if ci.prop_getters.get(pk, -1) < 0:
                ci.prop_getters[pk] = b.prop_getters[pk]
                ci.prop_getter_owners[pk] = b.prop_getter_owners.get(pk, b.cid)
        for pk2 in b.prop_setters:
            if ci.prop_setters.get(pk2, -1) < 0:
                ci.prop_setters[pk2] = b.prop_setters[pk2]
                ci.prop_setter_owners[pk2] = b.prop_setter_owners.get(pk2, b.cid)
        for pk3 in b.prop_deleters:
            if ci.prop_deleters.get(pk3, -1) < 0:
                ci.prop_deleters[pk3] = b.prop_deleters[pk3]
                ci.prop_deleter_owners[pk3] = b.prop_deleter_owners.get(pk3, b.cid)
        i: int = 0
        while i < len(b.lk_names):
            if cls_lk_find(ci, b.lk_names[i]) < 0:
                ci.lk_names.append(b.lk_names[i])
                ci.lk_slots.append(b.lk_slots[i])
                ci.lk_rets.append(b.lk_rets[i])
                ps: list[str] = []
                k: int = 0
                while k < len(b.lk_ptys[i]):
                    ps.append(b.lk_ptys[i][k])
                    k += 1
                ci.lk_ptys.append(ps)
                ns: list[str] = []
                k = 0
                while k < len(b.lk_pnames[i]):
                    ns.append(b.lk_pnames[i][k])
                    k += 1
                ci.lk_pnames.append(ns)
                ci.lk_own.append(b.lk_own[i])
                ci.lk_owner.append(b.lk_owner[i])
                ci.lk_kinds.append(b.lk_kinds[i])
            i += 1
        km += 1
    j: int = 0
    while j < ci.own_n:
        nm: str = ci.methods[j]
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 3:
            ci.prop_getters[nm] = j
            ci.prop_getter_owners[nm] = ci.cid
            j += 1
            continue
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 4:
            ci.prop_setters[nm] = j
            ci.prop_setter_owners[nm] = ci.cid
            j += 1
            continue
        if j < len(ci.method_kinds) and ci.method_kinds[j] == 5:
            ci.prop_deleters[nm] = j
            ci.prop_deleter_owners[nm] = ci.cid
            j += 1
            continue
        pos: int = cls_lk_find(ci, nm)
        if pos >= 0:
            ci.lk_slots[pos] = ci.method_slots[j]
            ci.lk_rets[pos] = ci.method_rets[j]
            ci.lk_ptys[pos] = ci.method_ptys[j]
            ci.lk_pnames[pos] = ci.method_pnames[j]
            ci.lk_own[pos] = j
            ci.lk_owner[pos] = ci.cid
            ci.lk_kinds[pos] = ci.method_kinds[j]
        else:
            ci.lk_names.append(nm)
            ci.lk_slots.append(ci.method_slots[j])
            ci.lk_rets.append(ci.method_rets[j])
            ci.lk_ptys.append(ci.method_ptys[j])
            ci.lk_pnames.append(ci.method_pnames[j])
            ci.lk_own.append(j)
            ci.lk_owner.append(ci.cid)
            ci.lk_kinds.append(ci.method_kinds[j])
        j += 1

def is_name_expr(node: Node) -> bool:
    return node.kind == "LEAF" and node.head.startswith("Name(")

def is_attribute_expr(node: Node) -> bool:
    return node.kind == "BIN" and node.head.startswith("Attribute(.")


def grp_all(n: Node, label: str) -> list[Node]:
    # Groups with repeated labels (dict literal key:/value: pairs): concatenate in order.
    out: list[Node] = []
    i: int = 0
    while i < len(n.groups):
        if n.groups[i].label == label:
            j: int = 0
            while j < len(n.groups[i].kids):
                out.append(n.groups[i].kids[j])
                j += 1
        i += 1
    return out

# 64-bit unsigned helpers (pa int is i64; split into 16-bit limbs to avoid signed overflow).
def u_mul64(a: int, b: int) -> int:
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

def u_lshr(h: int, k: int) -> int:
    return (h >> k) & ((1 << (64 - k)) - 1)

def u_hash(s: str) -> int:
    # std::hash<std::string> = libstdc++ _Hash_bytes(data, len, 0xc70f6907)
    data: bytes = s.encode()
    n: int = len(data)
    h: int = MUR_SEED ^ u_mul64(n, MUR_M)
    i: int = 0
    while i + 8 <= n:
        k: int = 0
        j: int = 0
        while j < 8:
            k = k | (data[i + j] << (8 * j))
            j += 1
        k = u_mul64(k, MUR_M)
        k = k ^ u_lshr(k, 47)
        k = u_mul64(k, MUR_M)
        h = h ^ k
        h = u_mul64(h, MUR_M)
        i += 8
    tail: int = 0
    j = 0
    while i + j < n:
        tail = tail | (data[i + j] << (8 * j))
        j += 1
    if j > 0:
        h = h ^ tail
        h = u_mul64(h, MUR_M)
    h = h ^ u_lshr(h, 47)
    h = u_mul64(h, MUR_M)
    h = h ^ u_lshr(h, 47)
    return h

def u_pow2_mod(m: int) -> int:
    # 2^64 mod m: pa int is i64 and u_hash may be negative (bit pattern is the
    # unsigned value); bucket indices must use unsigned modulo for libstdc++ size_t semantics.
    r: int = 1 % m
    i: int = 0
    while i < 64:
        r = (r * 2) % m
        i += 1
    return r

def u_mod(h: int, m: int) -> int:
    # pa/Python % gives a non-negative remainder (floor semantics), but the value is
    # unsigned U = h + 2^64; U % m = (h % m + 2^64 % m) % m.
    r: int = h % m
    if h < 0:
        r = (r + u_pow2_mod(m)) % m
    return r

def u_next_bkt(n: int) -> int:
    i: int = 0
    while i < len(PRIMES):
        if PRIMES[i] >= n:
            return PRIMES[i]
        i += 1
    unsup("unordered_map bucket count too large (>" + str(n) + ")")
    return 0

# libstdc++ unordered_map<string,Symbol> iteration-order simulation.
# Nodes are parallel arrays (names/nexts); buckets store the predecessor of the
# bucket-first node: -2 = empty bucket, -1 = _M_before_begin, >=0 = node index.
class UMap:
    def __init__(self) -> None:
        self.names: list[str] = []
        self.nexts: list[int] = []
        self.buckets: list[int] = [-2]
        self.before: int = -1
        self.count: int = 1
        self.next_resize: int = 0
        self.size: int = 0

    def find(self, name: str) -> int:
        p: int = self.before
        while p >= 0:
            if self.names[p] == name:
                return p
            p = self.nexts[p]
        return -1

    def rehash(self, nbk: int) -> None:
        order: list[int] = []
        p: int = self.before
        while p >= 0:
            order.append(p)
            p = self.nexts[p]
        nb: list[int] = []
        i: int = 0
        while i < nbk:
            nb.append(-2)
            i += 1
        self.buckets = nb
        self.before = -1
        begin_bkt: int = 0
        i = 0
        while i < len(order):
            q: int = order[i]
            self.nexts[q] = -1
            b: int = u_mod(u_hash(self.names[q]), nbk)
            if self.buckets[b] == -2:
                self.nexts[q] = self.before
                self.before = q
                self.buckets[b] = -1
                if self.nexts[q] >= 0:
                    self.buckets[begin_bkt] = q
                begin_bkt = b
            else:
                pred: int = self.buckets[b]
                if pred == -1:
                    self.nexts[q] = self.before
                    self.before = q
                else:
                    self.nexts[q] = self.nexts[pred]
                    self.nexts[pred] = q
            i += 1
        self.count = nbk

    def insert(self, name: str) -> None:
        if self.find(name) >= 0:
            return
        if self.size + 1 > self.next_resize:
            raw: int = self.size + 1
            if self.next_resize == 0 and raw < 11:
                raw = 11
            if raw >= self.count:
                grow: int = raw + 1
                if self.count * 2 > grow:
                    grow = self.count * 2
                nb: int = u_next_bkt(grow)
                self.rehash(nb)
                self.next_resize = nb
            else:
                self.next_resize = self.count
        node: int = len(self.names)
        self.names.append(name)
        self.nexts.append(-1)
        b: int = u_mod(u_hash(name), self.count)
        if self.buckets[b] == -2:
            self.nexts[node] = self.before
            self.before = node
            self.buckets[b] = -1
            if self.nexts[node] >= 0:
                old: int = self.nexts[node]
                self.buckets[u_mod(u_hash(self.names[old]), self.count)] = node
        else:
            pred: int = self.buckets[b]
            if pred == -1:
                self.nexts[node] = self.before
                self.before = node
            else:
                self.nexts[node] = self.nexts[pred]
                self.nexts[pred] = node
        self.size += 1

    def order(self) -> list[str]:
        out: list[str] = []
        p: int = self.before
        while p >= 0:
            out.append(self.names[p])
            p = self.nexts[p]
        return out

def um_order(names: list[str]) -> list[str]:
    m: UMap = UMap()
    i: int = 0
    while i < len(names):
        m.insert(names[i])
        i += 1
    return m.order()

# IR data structures (mirror the reference IR dump).
class Rec:
    def __init__(self) -> None:
        self.op: str = ""
        self.text: str = ""
        self.args: str = ""
        self.dash: int = 0
        self.encoded: str = ""
        self.uses: list[int] = []
        self.operands: IROperands = IROperands()
        self.dst: int = -1
        self.typ: str = ""
        self.line: int = 0
        # Lowering-only binding facts, consumed before IR packet serialization.
        self.local_read: int = -1
        self.local_store: int = -1
        self.local_clear: int = 0
        self.local_guard: int = 0
        self.local_zc: int = 0

class BBlk:
    def __init__(self, name: str) -> None:
        self.name: str = name
        self.insts: list[Rec] = []
        self.local_land: int = -1  # implicit edge from try entry to zero-cost handler

class ClosureEntry:
    def __init__(self, name: str, ty: str, annotated: int) -> None:
        self.name: str = name
        self.ty: str = ty
        self.annotated: int = annotated
        self.slot: int = -1  # Local cell slot; free variables are read in environment order.


def closure_index(name: str, entries: list[ClosureEntry]) -> int:
    for i, entry in enumerate(entries):
        if entry.name == name:
            return i
    return -1


class ChildCaps:
    def __init__(self, name: str, entries: list[ClosureEntry]) -> None:
        self.name: str = name
        self.entries: list[ClosureEntry] = entries


class CleanupEntry:
    # Push sites finish initializing the entry before lowering any body that can suspend.
    def __init__(self, kind: str, slot: int, body: list[Node]) -> None:
        self.kind: str = kind
        self.slot: int = slot
        self.body: list[Node] = body
        self.pending_slot: int = -1
        self.manager: int = -1
        self.exit_slot: int = -1
        self.exit_type: str = ""
        self.exit_args: int = 0
        self.break_target: int = -1
        self.continue_target: int = -1
        self.loop_depth: int = 0


class YieldDelegate:
    def __init__(self, resume_block: int, exception_slot: int, child_slot: int) -> None:
        self.resume_block: int = resume_block
        self.exception_slot: int = exception_slot
        self.child_slot: int = child_slot


class SlotOwnership:
    # Writes and dynamic-value history are dense. Borrow decisions are sparse:
    # a source borrow suppresses emission, a proven borrow only affects the final frame.
    def __init__(self) -> None:
        self.acquired: list[int] = []
        self.dynamic: list[int] = []
        self.borrowed: list[int] = []
        self.refined: list[int] = []
        self.written_params: list[int] = []

    def allocate(self) -> None:
        self.acquired.append(0)
        self.dynamic.append(0)

    def acquire(self, slot: int) -> None:
        self.acquired[slot] = 1

    def mark_dynamic(self, slot: int) -> None:
        self.dynamic[slot] = 1

    def borrow(self, slot: int) -> None:
        self.borrowed.append(slot)

    def refine(self, slot: int) -> None:
        self.acquired[slot] = 0
        self.refined.append(slot)

    def check(self, slots: int, params: int) -> None:
        if len(self.acquired) != slots or len(self.dynamic) != slots:
            raise ValueError("ownership: slot count mismatch")
        for flag in self.acquired:
            if flag != 0 and flag != 1:
                raise ValueError("ownership: invalid acquisition flag")
        for flag in self.dynamic:
            if flag != 0 and flag != 1:
                raise ValueError("ownership: invalid dynamic flag")
        for s in self.borrowed:
            if s < 0 or s >= slots:
                raise ValueError("ownership: invalid borrowed slot")
        for s in self.refined:
            if s < 0 or s >= slots or self.acquired[s] != 0:
                raise ValueError("ownership: inconsistent refined slot")
        for p in self.written_params:
            if p < 0 or p >= params:
                raise ValueError("ownership: invalid parameter index")


class IrFn:
    def __init__(self, idx: int, label: str, ret: str) -> None:
        self.match_bound: list[str] = []
        self.idx: int = idx
        self.label: str = label
        self.ret: str = ret
        self.params: list[int] = []      # Param slot numbers (in positional order)
        self.param_ty: list[str] = []
        self.slot_ty: list[str] = []
        self.ownership: SlotOwnership = SlotOwnership()
        self.ann_unknown: list[int] = []  # Explicit object/Any slots; not fixed by one scalar write
        self.slot_names: list[str] = []  # Slot number -> name (lookup)
        self.slot_ids: list[int] = []
        self.blocks: list[BBlk] = []
        self.cur: int = 0
        self.nv: int = 0
        self.vtypes: list[str] = []
        self.wire: str = ""
        self.literal_ids: list[int] = []
        self.big_ids: list[int] = []
        self.wire_weight: int = 0
        # Per-vreg non-negative flag (filled by fn_def via the nonneg rules, 0 from
        # fn_alloc). The div-const criterion is handed to asm through an in-process pool
        # (lower_base_a NN pool; IR text unchanged).
        self.vnn: list[int] = []
        self.suspend_slots: list[list[int]] = []
        self.suspend_lands: list[list[int]] = []
        self.loops_end: list[int] = []
        self.loops_cont: list[int] = []
        # Cleanup stack depth at each loop entry (break/continue leaving an exception
        # region emit cleanups down to this depth).
        self.loops_ck: list[int] = []
        # RC accounting (statement watermark / fresh_vregs): rc_pushes is the net
        # temp-stack push count (only move_fresh/take decrement), deciding mark/cleanup
        # emission; fresh records heap vregs just produced with a temp-stack reference.
        self.rc_pushes: int = 0
        self.fresh: list[int] = []
        self.fn_mark: int = -1
        self.fn_mark_used: int = 0
        self.param_slots: list[int] = []
        # Snapshots share completed entries, never the mutable stack itself.
        self.cleanups: list[CleanupEntry] = []
        self.close_snapshots: list[list[CleanupEntry]] = []
        self.replaying_close: bool = False
        # Whether currently inside a zero-cost try region: decides raise uses
        # pa_eh_raise* (_Unwind variant).
        self.zc_depth: int = 0
        # Lexically enclosing finally depth for the current try (under_finally
        # criterion: pf = own finally or this count > 0).
        self.under_fin: int = 0
        # Legacy setjmp: HandlerPush occurred in the function (old try path / with).
        # At -O0 the backend uses it only for the regalloc handler-hazard rule (slots
        # written in a protected region are not promoted to callee-saved registers); not
        # in the IR dump, handed to asm in-process.
        self.has_handlers: int = 0
        # Nested functions (closure subset):
        #   self_name/self_idx/self_fty: source name / global function index / func(...)
        #     type text when this function is a nested def; references to itself emit
        #     func.addr (not via slot/global).
        #   is_method: body built by compile_method (nested defs in methods fail closed;
        #     used in error messages).
        self.value_defs: dict[str, int] = {}
        self.value_choices: dict[str, list[int]] = {}
        self.import_choices: dict[str, list[int]] = {}
        self.call_choices: dict[int, list[int]] = {}
        self.self_name: str = ""
        self.self_idx: int = -1
        self.self_fty: str = ""
        self.is_method: int = 0
        # Multiple-inheritance adjustor thunk (this function shifts self by 8*delta then
        # calls the target).
        self.mi_thunk: int = 0
        self.mi_thunk_target: int = -1
        # Closures:
        #   pnames: param names (cell init / param checks).
        # Local cells and outer captures are registered in lexicographic order, carrying
        # name and type. env_slot: hidden closure env slot (unknown, allocated last;
        # entry %r10 writes it).
        self.pnames: list[str] = []
        # *args param slots (load.slot vreg type text uses tuple[T, ...]).
        self.vararg_slots: list[int] = []
        self.cells: list[ClosureEntry] = []
        self.captures: list[ClosureEntry] = []
        self.checked_cells: list[str] = []
        self.env_slot: int = -1
        # Nested def capture analysis results, in statement traversal order matching
        # emit_nested_bind (Node equality is instance identity in the pa subset, so use a
        # sequential cursor).
        self.child_caps: list[ChildCaps] = []
        self.child_cap_cur: int = 0
        # Synthetic lambda declaration maps (name -> function index, index -> captures).
        self.lambda_fis: dict[str, int] = {}
        self.lambda_caps: dict[int, list[ClosureEntry]] = {}
        # Coroutine resume state machine fields.
        self.is_coro: int = 0
        # Suspendable frame kind (0 = plain function; 1 = generator resume;
        # 2 = coroutine/async generator resume). is_coro is 1 for both; subset checks that
        # must distinguish them use this field.
        self.gen_kind: int = 0
        # Generator element domain (Y in generator[Y]); yield values entering the dynamic
        # domain are encoded by it.
        self.gen_yield_ty: str = ""
        self.gen_mark_slot: int = -1
        self.gen_exc_cur: int = -1
        self.gen_exc_top: int = -1
        self.gen_exc_tok: int = -1
        self.gen_async_result: str = ""
        self.gen_states: list[int] = []
        self.gen_cont: list[int] = []
        self.gen_state_next: int = 0
        # yield from delegation state. When a delegated suspension point is hit by
        # throw(), the frame exception goes to the child generator (see gen_dispatch_throw
        # delegate branch); close shuts down the child first (cleanups inside-out).
        # Aligned by index with gen_states (-1 = non-delegate suspension point).
        self.delegates: list[YieldDelegate] = []

def has_child_def(f: IrFn, name: str) -> bool:
    i: int = 0
    while i < len(f.child_caps):
        if f.child_caps[i].name == name:
            return True
        i += 1
    return False

def next_child_caps(f: IrFn) -> ChildCaps:
    ck: int = f.child_cap_cur
    f.child_cap_cur = ck + 1
    if ck >= 0 and ck < len(f.child_caps):
        return f.child_caps[ck]
    return ChildCaps("", [])

class ReleaseSites:
    def __init__(self) -> None:
        self.blocks: list[int] = []
        self.functions: list[int] = []
        self.owned: list[str] = []
        self.pending_blocks: list[int] = []
        self.pending_owned: list[str] = []


class IrMod:
    def __init__(self, srcpath: str, identity: ModuleIdentity) -> None:
        self.identity: ModuleIdentity = identity
        self.dynamic_sites: int = 0
        self.options: LowerOptions = LowerOptions()
        self.releases: ReleaseSites = ReleaseSites()
        self.imports: PyImportContext = PyImportContext(srcpath, identity.runtime_name)
        self.scanning_parent: int = 0
        self.semantic: SemanticModel = self.imports.semantic
        self.fn_defaults: dict[str, int] = {}
        self.rebound: set[str] = set()
        self.decor_types: dict[str, str] = {}
        self.wrappers: list[FtWrapper] = []
        self.import_choices: dict[str, list[int]] = {}
        self.policy: EmissionPolicy = EmissionPolicy(False)
        self.facts: LoweringFacts = LoweringFacts()
        self.mixed_globals: list[str] = []
        self.annotated_globals: set[str] = set()
        # Conservative compile-time pattern variable map for re.Pattern.findall.
        self.re_pat_lits: dict[str, str] = {}
        self.re_pat_bad: set[str] = set()
        # Each lowering owns its container literals and usage evidence; never passed
        # between modules.
        self.empty_literals: set[str] = set()
        self.conflicting_lists: set[str] = set()
        self.loop_holes: set[str] = set()
        self.globals_n: list[str] = []
        self.globals_t: list[str] = []
        self.strings: list[str] = []
        # String constant pool dedups by str/bytes domain: b"hello" and "hello" with the
        # same content are two pool entries, required for byte-exact IR.
        # 0 = str, 1 = bytes.
        self.str_bytes: list[int] = []
        # Big literal pool (decimal strings with sign; dedup by first use).
        # Pools travel with the module; text IR stores only indices.
        self.bigs: list[str] = []
        self.funcs: list[IrFn] = []
        self.srcpath: str = srcpath
        self.cur_line: int = 0
        self.fn_names: list[str] = self.semantic.names
        self.default_owners: dict[int, str] = {}
        self.default_offsets: dict[int, int] = {}
        self.decor_targets: dict[int, int] = {}
        self.body_roots: list[int] = []
        self.body_plans: dict[int, BodyPlan] = {}
        self.fn_expected: list[int] = []  # Top-level function name -> expected index (stable after class methods)
        # Function AST nodes for missing-annotation inference (same order as fn_names).
        self.fn_nodes: list[Node] = []
        # Module statements needed during inference (root scope of call-site evidence scan).
        self.mod_body: list[Node] = []
        # Per-def line numbers (same order as fn_names): lookup key for nested defs
        # ((name, line) is unique, avoiding mismatches from duplicate names or inference
        # running before compilation).
        self.fn_info: list[FunctionInfo] = self.semantic.signatures
        # Expression line numbers: outer expression nodes in a single-line statement use
        # the statement line; f-string embedded expressions start at 1 in the sub-parser.
        self.expr_line: int = 0
        # Expected type of empty container literals (from typecheck expected context);
        # AnnAssign sets the annotation type before evaluating the RHS.
        self.expect: str = ""
        # Function index cursor for precompute (used recursively by precompute_stmts).
        self.fn_scan_count: int = 1
        self.vt_wrappers: list[IrFn] = []
        # Async flags indexed like fn_names (1 = coroutine; dual function slot).
        self.fn_async: list[int] = []
        self.fn_gen: list[int] = []  # Generator flag (1 = generator; dual function slot)
        self.gen_count: int = 0  # Generator table index (N in gen.new gN)
        self.gen_meta: list[str] = []  # Generator metadata lines (channel to asm)
        # Class-body evaluation namespace. One class body is evaluated at a time
        # (nested class definitions are unmodeled).
        self.cb_names: list[str] = []
        self.cb_vals: list[int] = []
        self.cb_tys: list[str] = []
        self.cb_attr_names: list[str] = []
        self.cb_attr_gis: list[int] = []
        self.cb_attr_tys: list[str] = []
        self.smap: dict[str, int] = {}
        self.transport: BodyTransport = BodyTransport()

def reset_globals(m: IrMod) -> None:
    m.globals_n = []
    m.globals_t = []
    m.semantic.variables = BindingIndex(0)

def gfind(m: IrMod, name: str) -> int:
    return m.semantic.variables.lookup(m.globals_n, name)

def gadd(m: IrMod, name: str, ty: str) -> int:
    gi: int = gfind(m, name)
    if gi >= 0:
        return gi
    m.globals_n.append(name)
    m.globals_t.append(ty)
    m.semantic.variables.extend(m.globals_n)
    return len(m.globals_n) - 1

def intern_str(m: IrMod, s: str) -> int:
    si: int = m.smap.get(s, -1)
    if si >= 0:
        return si
    m.strings.append(s)
    m.str_bytes.append(0)
    m.smap[s] = len(m.strings) - 1
    return len(m.strings) - 1

def intern_bytes(m: IrMod, s: str) -> int:
    # bytes literal interning: never dedups with str pool entries.
    i: int = 0
    while i < len(m.strings):
        if m.str_bytes[i] == 1 and m.strings[i] == s:
            return i
        i += 1
    m.strings.append(s)
    m.str_bytes.append(1)
    return len(m.strings) - 1

def intern_big(m: IrMod, dec: str) -> int:
    i: int = 0
    while i < len(m.bigs):
        if m.bigs[i] == dec:
            return i
        i += 1
    m.bigs.append(dec)
    return len(m.bigs) - 1

def list_alias_conflict(src: str, dst: str) -> bool:
    # Writing a static concrete element type into a mutable dynamic slot corrupts the
    # static view; strip common list shells (outer copy is not a deep copy).
    # list[float] has the elem_kind=4 dynamic-write guard.
    if src == dst or not src.startswith("list[") or not dst.startswith("list["):
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    if dst != "unknown":
        return False
    if src == "" or src == "unknown" or src == "object" or src == IR_FLOAT:
        return False
    return True

def dict_elem_share_conflict(src: str, dst: str) -> bool:
    if src == dst:
        return False
    if src.startswith("list[") and dst.startswith("list["):
        return list_alias_conflict(src, dst)
    if src.startswith("dict[") and dst.startswith("dict["):
        return dict_alias_conflict(src, dst)
    if dst != "unknown":
        return False
    if src == "" or src == "unknown" or src == "object" or src == IR_FLOAT:
        return False
    return True

def dict_alias_conflict(src: str, dst: str) -> bool:
    if src == dst or not src.startswith("dict[") or not dst.startswith("dict["):
        return False
    sp: list[str] = ty_split_top(src[5:len(src) - 1])
    dp: list[str] = ty_split_top(dst[5:len(dst) - 1])
    if len(sp) < 2 or len(dp) < 2:
        return False
    return dict_elem_share_conflict(sp[0], dp[0]) or dict_elem_share_conflict(sp[1], dp[1])

def list_int_alias_conflict(src: str, dst: str) -> bool:
    # Older layer-wise int->unknown check for generic bind paths with no value node.
    if src == dst or not dst.startswith("list["):
        return False
    while src.startswith("list[") and dst.startswith("list["):
        src = src[5:len(src) - 1]
        dst = dst[5:len(dst) - 1]
    return src == IR_INT and dst == "unknown"

def check_dynamic_list_alias(src: str, dst: str) -> None:
    if list_alias_conflict(src, dst) or dict_alias_conflict(src, dst):
        unsup("int list cannot share storage with a mutable dynamic list")

def tt_type_code(nm: str) -> int:
    # Runtime type code of isinstance targets (third arg of pa_any_type_is).
    # Index order = code order; unmodeled names -1.
    codes: list[str] = ["bool", "int", "float", "str", "bytes",
                        "list", "dict", "tuple", "set"]
    for i, item in enumerate(codes):
        if item == nm:
            return i + 1
    return -1

def gen_dict_unpack(m: IrMod, f: IrFn, env: Env, d: int, ty: str, uvn: Node) -> None:
    src_ty: str = expr_type(m, env, uvn)
    sk: str = m.semantic.types.dict_key(src_ty)
    sv: str = m.semantic.types.dict_value(src_ty)
    kt: str = m.semantic.types.dict_key(ty)
    vt: str = m.semantic.types.dict_value(ty)
    if (sv in ("unknown", "object", "") or (sv != vt and sv.find("[unknown]") >= 0)) and \
            vt not in ("unknown", "object", "") and \
            sk in (kt, "unknown", "object", ""):
        if not m.policy.canonical_serialization and (dyn_target_needs_desc(m, kt) or dyn_target_needs_desc(m, vt)):
            nd: str = dyn_desc_of(m, ty)
            if nd != "" and nd != "?":
                uv0: int = gen_expr(m, f, env, uvn)
                e_call_rt_void(m, f, "pa_dyn_check_nested",
                               [uv0, e_const_str(m, f, intern_str(m, nd))])
                e_call_rt_void(m, f, "pa_dict_update", [d, uv0])
                return
        kk: list[int] = dyn_elem_check_code(m, "unknown", kt)
        vk: list[int] = dyn_elem_check_code(m, "unknown", vt)
        if kk[0] != 0 or vk[0] != 0:
            uv: int = gen_expr(m, f, env, uvn)
            e_call_rt_void(m, f, "pa_dyn_check_dict",
                           [uv, e_const_int(m, f, kk[0]), e_const_int(m, f, kk[1]),
                            e_const_int(m, f, vk[0]), e_const_int(m, f, vk[1])])
            e_call_rt_void(m, f, "pa_dict_update", [d, uv])
            return
    update: str = dict_source_op(m, env, ty, uvn, "dict unpack")
    uv2: int = gen_expr(m, f, env, uvn)
    e_call_rt_void(m, f, update, [d, uv2])

def dyn_elem_check_code(m: IrMod, src_elem: str, dst_elem: str) -> list[int]:
    if src_elem != "unknown" and src_elem != "object" and src_elem != "":
        return [0, 0]
    if dst_elem == "" or dst_elem == "unknown" or dst_elem == "object":
        return [0, 0]
    if ty_opt_inner(dst_elem) != "":
        return [0, 0]
    if dst_elem == IR_INT:
        return [5, tt_type_code(IR_INT)]
    if dst_elem == IR_STR or dst_elem == "bytes":
        c: int = tt_type_code(dst_elem)
        if c > 0:
            return [6, c]
        return [0, 0]
    if m.policy.canonical_serialization and (dst_elem == IR_FLOAT or dst_elem == IR_BOOL or dst_elem == "big"):
        return [7, 0]
    if dst_elem == IR_FLOAT:
        return [7, 3]
    if dst_elem == IR_BOOL:
        return [7, 1]
    if dst_elem == "big":
        return [7, 6]
    if ty_is_cls(m.imports, dst_elem):
        ci: int = cls_find(m.imports, dst_elem)
        if ci >= 0:
            return [2, m.imports.registry.items[ci].cid]
    return [0, 0]


def check_int_list_words(m: IrMod, f: IrFn, v: int, src: str, dst: str) -> None:
    # Runtime guard before binding a dynamic container to a static element container:
    # lists use kind 5/6/2/4, dicts use pa_dyn_check_dict per key/value.
    if not m.policy.dynamic_values or src == IR_NONE:
        return
    if src != dst and dst.startswith("set[") and numeric_optional(m, dst[4:len(dst) - 1]):
        dyn_emit_nested_check(m, f, v, dst)
        return
    if dst.startswith("dict[") and len(dst) > 6:
        dp: list[str] = ty_split_top(dst[5:len(dst) - 1])
        if not m.policy.canonical_serialization and len(dp) >= 2 and src != dst and \
                (dyn_target_needs_desc(m, dp[0]) or dyn_target_needs_desc(m, dp[1])):
            if dyn_emit_nested_check(m, f, v, dst):
                return
        if not src.startswith("dict["):
            return
        sp: list[str] = ty_split_top(src[5:len(src) - 1])
        if len(sp) < 2 or len(dp) < 2:
            return
        kk: list[int] = dyn_elem_check_code(m, sp[0], dp[0])
        vk: list[int] = dyn_elem_check_code(m, sp[1], dp[1])
        if kk[0] != 0 or vk[0] != 0:
            e_call_rt_void(m, f, "pa_dyn_check_dict",
                           [v, e_const_int(m, f, kk[0]), e_const_int(m, f, kk[1]),
                            e_const_int(m, f, vk[0]), e_const_int(m, f, vk[1])])
        return
    if not dst.startswith("list[") or len(dst) <= 6:
        return
    et: str = dst[5:len(dst) - 1]
    if not m.policy.canonical_serialization and src != dst and dyn_target_needs_desc(m, et):
        if dyn_emit_nested_check(m, f, v, dst):
            return
    if src != "list[unknown]":
        return
    if et == "" or et == "unknown" or et == "object":
        return
    if et == IR_INT:
        code: int = tt_type_code(IR_INT)
        e_call_rt_void(m, f, "pa_dyn_check", [v, e_const_int(m, f, 5), e_const_int(m, f, code)])
        return
    if et == IR_STR or et == "bytes":
        return
    dyn_assign_check(m, f, v, "unknown", dst)
