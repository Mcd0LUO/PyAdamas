# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_decl_a.py —— R73 新增段：lower_decl 尾段（类属性读/存降级，保持每段 <=1200 行）。
# 顺序契约：lower_decl.py → lower_decl_a.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
def cls_cattr_dyn_ok(ci: Cls, name: str) -> int:
    # 实例读类属性时 stage0 按运行期类号派发（class_attr_load_dyn）：只要某个
    # 本地派生类重新声明了同名属性，静态读就不等价。窄子集遇到即 fail-closed。
    i: int = 0
    while i < len(CLASSES):
        k: Cls = CLASSES[i]
        if k.cid != ci.cid and cls_cattr_decl(k, name) >= 0:
            q: int = k.base_cid
            while q >= 0:
                if q == ci.cid:
                    return 0
                q = CLASSES[q].base_cid
        i += 1
    return 1


def cls_cattr_load(m: IrMod, f: IrFn, ci: Cls, name: str) -> int:
    if cls_cattr_dyn_ok(ci, name) == 0:
        unsup("class attribute dynamic dispatch " + ci.name + "." + name)
    oi: int = cls_cattr_owner(ci, name)
    if oi < 0:
        unsup("class attribute not declared: " + ci.name + "." + name)
    owner: Cls = CLASSES[oi]
    di: int = cls_cattr_decl(owner, name)
    ty: str = owner.class_attr_tys[di]
    if ty == "":
        # 非字面量类属性值延迟到类体求值点定型：方法体（先于类体求值编译）
        # 引用它时类型还不知道 -> fail-closed。
        unsup("class attribute type not inferred: " + owner.name + "." + name)
    gi: int = cls_cattr_global(m, owner, name)
    return e_load_global(m, f, gi, ty)


def cls_cattr_store(m: IrMod, f: IrFn, ci: Cls, name: str, v: int, vty: str) -> None:
