# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_mod.py —— R73 模块模式发射段（多模块编译链：模块 .s 的 init/ready/
#   符号导出；入口 main 包装器从 asm.py 尾段原样移入）。
# 顺序契约：asm_func.py → asm.py → asm_mod.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# R73 模块编译链（docs/arch/168-r73-selfhost-modules.md）：canonical 单文件发射的
# 对偶 —— 被导入模块的 .s 必须定义 pyadamas$<enc(mod)>$v$0$ 前缀的全局符号、
# ready/init 与 roots，并额外导出类 vtable/own_slots/方法别名（C++ codegen 的
# export_cls 口径）。入口模块仍走 main（进程级初始化），被导入模块走 init
# 包装器（只登记本模块字面量/元数据后尾跳 __pa_init；GC 根表在 __pa_init
# 序言里交给运行时，见 asm_func.emit_func）。


def asm_emit_main(st: EmitState, m: Module) -> None:
    # 入口模块 main：进程级初始化 + call __pa_main。原 asm.py emit_module 尾段
    # 原样移入（canonical 572 逐字节不变；只把 ENTRY_SYM 换成 mod_sym()）。
    emit(st, "\t.text")
    emit(st, "\t.globl main")
    emit(st, "\t.type main, @function")
    emit(st, "main:")
    emit(st, "\t.cfi_startproc")
    emit(st, "\tpushq %rbp")
    emit(st, "\t.cfi_def_cfa_offset 16")
    emit(st, "\t.cfi_offset %rbp, -16")
    emit(st, "\tmovq %rsp, %rbp")
    emit(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tsubq $16, %rsp")
    emit(st, "\tmovq %rdi, (%rsp)")
    emit(st, "\tmovq %rsi, 8(%rsp)")
    emit(st, "\tleaq " + mod_sym() + "$roots(%rip), %rdi")
    # R46：GC 根表只数本模块全局（stage0 local_global_count 跳过 external）。
    local_n: int = 0
    gi2: int = 0
    while gi2 < len(m.globals):
        if extern_global_name(m.globals[gi2]) == 0:
            local_n += 1
        gi2 += 1
    emit(st, "\tmovq $" + str(local_n) + ", %rsi")
    emit(st, "\tmovq %rbp, %rdx")
    emit(st, "\tcall pa_gc_init")
    emit(st, "\tcall pa_rc_stats_init")
    if module_has_unknown_vreg(m) == 0 and module_has_big(m) == 0:
        # stage0：big 模块令 needs_dynamic_big=true → needs_unknown_index=true，
        # 入口不发 pa_disable_unknown_index（未知域探针要查存活堆索引）。
        emit(st, "\tcall pa_disable_unknown_index")
    emit(st, "\tleaq .Lstrtab(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", %rsi")
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), %rdi")
        emit(st, "\tcall pa_dyn_register_meta")
    emit(st, "\tleaq .Ldbgtab(%rip), %rdi")
    emit(st, "\tcall pa_debug_register")
    emit(st, "\tmovslq (%rsp), %rdi")
    emit(st, "\tmovq 8(%rsp), %rsi")
    emit(st, "\tcall pa_sys_set_args")
    emit(st, "\taddq $16, %rsp")
    emit(st, "\tcall " + entry_ref(0))
    emit(st, "\tpopq %rbp")
    emit(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tret")
    emit(st, "\t.cfi_endproc")
    emit(st, "\t.size main, .-main")
    emit_eh_tables(st)
    emit(st, "\t.section .note.GNU-stack,\"\",@progbits")


def asm_emit_module_init(st: EmitState, m: Module) -> None:
    # 被导入模块 init（stage0 codegen.cpp 的非入口分支）：登记本模块字面量/类元
    # 数据/调试表后尾跳 __pa_init。进程级初始化（gc_init/sys_set_args/...）只在
    # 入口 main 做；GC 根表在 __pa_init 序言里交给运行时。
    sym: str = mod_sym() + "$init"
    emit(st, "\t.text")
    emit(st, "\t.globl " + sym)
    emit(st, "\t.type " + sym + ", @function")
    emit(st, sym + ":")
    emit(st, "\t.cfi_startproc")
    emit(st, "\tpushq %rbp")
    emit(st, "\t.cfi_def_cfa_offset 16")
    emit(st, "\t.cfi_offset %rbp, -16")
    emit(st, "\tmovq %rsp, %rbp")
    emit(st, "\t.cfi_def_cfa_register %rbp")
    emit(st, "\tleaq .Lstrtab(%rip), %rdi")
    emit(st, "\tmovq $" + str(len(m.strings) + len(m.bigs)) + ", %rsi")
    emit(st, "\tcall pa_register_literals")
    emit(st, "\tcall pa_static_strs_init")
    if m.has_named_classes == 1:
        emit(st, "\tleaq .Lvtnamesreg(%rip), %rdi")
        emit(st, "\tcall pa_dyn_register_meta")
    emit(st, "\tleaq .Ldbgtab(%rip), %rdi")
    emit(st, "\tcall pa_debug_register")
    emit(st, "\tpopq %rbp")
    emit(st, "\t.cfi_def_cfa %rsp, 8")
    emit(st, "\tjmp " + entry_ref(0))
    emit(st, "\t.cfi_endproc")
    emit_eh_tables(st)
    emit(st, "\t.section .note.GNU-stack,\"\",@progbits")


def asm_emit_module_ready(st: EmitState) -> None:
    # 非入口模块的一次性初始化标志（stage0 codegen.cpp：.bss 里的 $ready）。
    # 放在 roots 之后、类元数据之前（与 stage0 的段顺序一致，便于对拍）。
    if mod_is_entry() == 1:
        return
    sym: str = mod_sym() + "$ready"
    emit(st, "\t.bss")
    emit(st, "\t.align 8")
    emit(st, "\t.globl " + sym)
    emit(st, sym + ":")
    emit(st, "\t.zero 8")


def asm_emit_gc_add_roots(st: EmitState, m: Module) -> None:
    # 被导入模块的 __pa_init 序言：先把本模块全局根表交给 GC（stage0
    # backend/block.cpp：!is_entry && fi == entry 时发 pa_gc_add_roots）。
    local_n: int = 0
    gi: int = 0
    while gi < len(m.globals):
        if extern_global_name(m.globals[gi]) == 0:
            local_n += 1
        gi += 1
    emit(st, "\tleaq " + mod_sym() + "$roots(%rip), " + ARG_REGS[0])
    emit(st, "\tmovq $" + str(local_n) + ", " + ARG_REGS[1])
    emit(st, "\tcall pa_gc_add_roots")


def asm_export_class_syms(m: Module, st: EmitState) -> None:
    # 非入口模块的类导出（stage0 codegen.cpp export_cls 口径）：导入方构造模块类
    # 要引用 $n$<Cls>（bss 里的 ctor 全局，global_sym 已给）、继承/直调要引用
    # $vt$/$ms$/$os$。用 .set 别名指到本文件内的 .L 标签，与在标签处直接发
    # .globl 等价（.L 标签是文件内局部，别名导出后取地址/重定位一致）。
    if mod_is_entry() == 1 or len(m.cls_names) == 0:
        return
    last: dict[str, int] = {}
    i: int = 0
    while i < len(m.cls_names):
        last[m.cls_names[i]] = i
        i += 1
    pre: str = mod_sym()
    i = 0
    while i < len(m.cls_names):
        cn: str = m.cls_names[i]
        if last[cn] != i:
            i += 1
            continue
        vt_sym: str = pre + "$vt$" + cn
        emit(st, "\t.globl " + vt_sym)
        emit(st, "\t.hidden " + vt_sym)
        emit(st, "\t.set " + vt_sym + ", .Lvt" + str(i))
        os_sym: str = pre + "$os$" + cn
        emit(st, "\t.globl " + os_sym)
        emit(st, "\t.hidden " + os_sym)
        emit(st, "\t.set " + os_sym + ", .Lvtown" + str(i))
        vt: list[int] = m.cls_vtables[i]
        k: int = 0
        while k < len(vt):
            if vt[k] >= 0:
                ms_sym: str = pre + "$ms$" + cn + "$" + str(k)
                emit(st, "\t.globl " + ms_sym)
                emit(st, "\t.hidden " + ms_sym)
                emit(st, "\t.set " + ms_sym + ", " + entry_ref(vt[k]))
            k += 1
        i += 1
