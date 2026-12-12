# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_stmt_z.py —— R59：lower_stmt.py 尾段按原行序切出（m4-parity/cov 合并后 >1200 行）。
# 顺序契约：lower_stmt.py → lower_stmt_z.py → lower_raise.py → lower_stmt2.py。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译。
# ── R43-SPLIT-HEADER 结束 ──
    s: int = fn_slot_find(f, nm)
    if s >= 0:
        return f.slot_ty[s]
    gi: int = gfind(m, nm)
    if gi >= 0:
        return m.globals_t[gi]
    vi: int = env.find(nm)
    if vi >= 0:
        return env.tys[vi]
    return ""
