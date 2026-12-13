# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_op_method_a.py —— R74 从 lower_op_method.py 尾段切出（原行 1189-1211：
# 全局空容器洞细化 refine_* 助手；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_op_method.py → lower_op_method_a.py → lower_call_b.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
                j += 1
        elif k == "FUNCDEF" or k == "CLASSDEF":
            pass
        else:
            j = 0
            while j < len(st.groups):
                refine_expr(m, env, st.groups[j].kids[0])
                j += 1
            # ExprStmt / Return / Raise 这类语句的表达式在 kids 里（parser
            # 的 BIN 语句节点），也要走一遍细化证据扫描。
            j = 0
            while j < len(st.kids):
                refine_expr(m, env, st.kids[j])
                j += 1
        i += 1


def refine_empty_globals(m: IrMod, env: Env, stmts: list[Node]) -> None:
    # 按模块级语句顺序收集 list[unknown] 全局的细化证据（stage0 typecheck 的
    # 洞回填口径：append/insert/extend 的元素类型、已知 list[T] 形参的实参、
    # 下标写/重绑定的值类型）。无证据时保持 list[unknown]（542_bisect_accept
    # 里 `b = []` 只被未知签名函数消费，stage0 就停在 list[unknown]）。
    refine_stmts(m, env, stmts)
