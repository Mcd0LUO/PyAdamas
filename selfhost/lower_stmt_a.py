# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_a.py —— selfhost/lower_stmt.py 尾段（R60 行限再切，按原行序纯文本切片，无逻辑改动）。
# 顺序契约：lower_stmt.py → lower_stmt_a.py → lower_stmt_z.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──

def iter_ann_ret(ity: str, name: str) -> str:
    # __iter__ 的**原始注解**返回类型（hoist 全局推断口径；不做推断）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_rets[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET_ANN[row]

def iter_m_slot(ity: str, name: str) -> int:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_slots[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_SLOT[row]

def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # 循环目标的声明类型（stage0 tc_.type_of(f.target)；unknown 表示无标注）。
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return ""
    nm: str = head_args(tg.head)
    # __iter__ 的**原始注解**返回类型（hoist 全局推断口径；不做推断）。
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_rets[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_RET_ANN[row]


def iter_m_slot(ity: str, name: str) -> int:
    if ty_is_cls(ity) == 1:
        ci: int = cls_find(ity)
        mi: int = cls_method_find(CLASSES[ci], name)
        return CLASSES[ci].method_slots[mi]
    pci: int = pymodcls_by_ty(ity)
    row: int = pymodcls_method_row(pci, name)
    return PM_M_SLOT[row]


def for_target_ty(m: IrMod, f: IrFn, env: Env, tg: Node) -> str:
    # 循环目标的声明类型（stage0 tc_.type_of(f.target)；unknown 表示无标注）。
    if tg.kind != "LEAF" or tg.head[0:5] != "Name(":
        return ""
    nm: str = head_args(tg.head)
