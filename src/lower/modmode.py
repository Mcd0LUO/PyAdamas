# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_modmode.py —— R73 模块模式（多模块编译链）的 lower 侧助手段：
#   模块顶层函数名/返回类型、__name__ 值、入口/模块 exit 清理分派、模块顶层判定。
# 顺序契约：lower_mod2.py → lower_async.py → ... → lower_modmode.py（lower 组尾；
#   各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# R73（docs/arch/168-r73-selfhost-modules.md）：被导入模块用与入口同一套 lower，
# 差异只有四处（与 stage0 src/lower/lower.cpp 的 opts_.is_entry 分支同口径）：
#   1) 顶层函数名 __pa_init（返回 None，不是 __pa_main/int）；
#   2) __name__ 全局 = 模块运行时名（不是 "__main__"）；
#   3) lang_gaps 运行期门控只在入口发（进程级开关）；
#   4) 出口不做 vt/gc/rc shutdown 与全局释放（模块初始化后进程继续）。


def mod_lang_gaps_enable(m: IrMod, f: IrFn) -> None:
    # stage0 lower.cpp：`if (opts_.lang_gaps && opts_.is_entry) call_void(LangGapsEnable)`。
    if mod_is_entry() == 1 and lg_on() == 1:
        e_call_rt_void(m, f, "pa_lang_gaps_enable", [])


def mod_entry_tail(m: IrMod, f0: IrFn) -> None:
    # 模块顶层函数（f0）的出口（stage0 Lowerer::run 尾 + emit_return 的 is_entry 分支）。
    if not fn_term(f0):
        # 只发实际需要的返回常量（与 stage0 同 vreg 数：入口 const.int 0，
        # 模块 const.none —— 多建一个 vreg 会让模块 .s 与 stage0 出现编号差）。
        # 只发一个常量 vreg（if/else 两个分支都求值会多建 vreg，IR 与 stage0 差号）。
        retv: int = 0
        if mod_is_entry() == 1:
            retv = e_const_int(m, f0, 0)
        else:
            retv = e_const_none(m, f0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        record_early_site(m, f0)
        release_heap_slots(m, f0)
        if mod_is_entry() == 1:
            # 入口独有：vthread drain / 全局释放 / GC/RC shutdown（模块初始化后
            # 进程要继续，绝不能做这几步 —— 做了就是「导入即销毁全局」）。
            e_call_rt_void(m, f0, "pa_vt_shutdown", [])
            release_globals(m, f0)
            e_call_rt_void(m, f0, "pa_gc_shutdown", [])
            e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # 顶层函数的入口 mark 行号为 0（IR dump 里 `; int`/`; None` 不带 @N）。
        r1: Rec = Rec()
        r1.op = "call.rt"
        r1.text = vs(f0.fn_mark) + " = call.rt pa_rc_mark()"
        r1.dst = f0.fn_mark
        r1.typ = IR_INT
        r1.line = 0
        f0.blocks[0].insts.insert(0, r1)


def mod_is_toplevel_label(lbl: str) -> int:
    # 模块顶层作用域判定（替代写死的 f.label == "__pa_main"）：入口 __pa_main、
    # 被导入模块 __pa_init。函数体内的 import/from-import 走局部绑定路径。
    if lbl == mod_entry_fn_name():
        return 1
    return 0
