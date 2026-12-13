# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_pymod_a.py —— R74 从 lower_pymod.py 尾段切出（原行 1191-1202：
# from-import 绑定表；纯文本切片，<=1200 行硬限）。
# 顺序契约：lower_pymod.py → lower_pymod_a.py → lower_pymodimp.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
PY_FN_PARAMS: list[list[str]] = []
PY_FN_DEFS: list[list[str]] = []
PY_FN_PNAMES: list[list[str]] = []
PY_FN_RET: list[str] = []
PY_CNST_KEY: list[str] = []
PY_CNST_TY: list[str] = []
PY_CLS_KEY: list[str] = []
PY_FROM_N: list[str] = []
PY_FROM_MOD: list[str] = []
PY_FROM_MEM: list[str] = []
PY_FROM_KIND: list[int] = []
PY_FROM_TY: list[str] = []
