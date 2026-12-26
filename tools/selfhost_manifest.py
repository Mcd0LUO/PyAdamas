#!/usr/bin/env python3
"""tools/selfhost_manifest.py -- selfhost 拼接顺序的单一事实来源（R43 全量拆分）。

背景：R39 把 asm.py / lower.py 拆成多段；R43 建立分片顺序契约；P0 把历史文本切片
重整为顶层声明/方法包装边界，使 src 下每个 .py 语法完整。每个拆分段文件头仍保留
R43-SPLIT-HEADER 顺序契约注释块；分片契约由 tools/selfhost_split_check.py 校验。

所有 harness/工具必须经本模块取顺序（禁止 glob 排序）。CLI 供 shell 脚本使用：
  python3 tools/selfhost_manifest.py --group asm          # 打印相对仓库根的显式文件列表
  python3 tools/selfhost_manifest.py --emit compiler      # 打印 canonical 编译器拼接源码
  python3 tools/selfhost_manifest.py --emit asm_ir        # 打印 IR 发射器拼接源码（含 main）
  python3 tools/selfhost_manifest.py --emit-modules DIR   # 生成 module-build 用的整模块文件
  python3 tools/selfhost_manifest.py --list               # 列出所有组
"""
import argparse
import collections
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from compiler_layout import source_path
SELFHOST = os.path.join(ROOT, "src")
NL = chr(10)

# 显式顺序（与各拆分段文件头的「顺序契约」一致，禁止 glob/排序依赖）。
GROUPS = collections.OrderedDict([
    ("shared", ["shared_compare.py"]),
    ("facts", ["shared_type_rules.py", "shared_facts.py", "shared_operands.py",
               "shared_runtime_layout.py", "shared_runtime_abi.py"]),
    ("lexer", ["lexer.py"]),
    ("parser", ["parser.py", "parser_parse.py", "parser_atom.py", "parser_methods2.py", "parser_main.py"]),
    ("desugar", ["desugar.py", "desugar_class.py", "desugar_dataclass.py"]),
    ("typecheck", ["typecheck.py", "tc_helpers.py", "tc_decl.py", "tc_stmt.py", "tc_expr.py", "tc_methods.py", "tc_main.py"]),
    ("asm", ["asm_abi.py", "asm_parse_meta.py", "asm_machine_abi.py", "asm_machine_frame.py",
             "asm_machine.py", "asm_parse.py", "asm_sort.py", "asm_emit_fixed.py",
             "asm_machine_schedule.py", "asm_analysis.py",
            "asm_o2a.py", "asm_win64.py", "asm_o2.py",
             # M4：asm_o2a 追加帧记录 scan 清单/temp 区扫描位图的进程内元数据
             # 交接（lower slot_unknown 池 + vreg maybe-pointer 池；-O0 零调用）。
             # M4：asm_nn.py 追加 vreg_nonneg 进程内交接（lower NN 池 + inline
             # INL_NN 稀疏表 + -O2 div-const 判据消费；-O0 零调用）。
             "asm_nn.py",
             # M4 caller-saved 子轨：-O2 caller-saved 变量池（stage0 cpp-final:src/backend/regalloc_temp.cpp
             # 的 must-clean 破坏分析 + %r11 分配；PYADAMAS_RA_CALLER 门控）。
             "asm_o2_ra.py",
             # M4 生产 RA：命名槽线性扫描（stage0 cpp-final:src/backend/regalloc_scan.cpp
             # assign_slot_regs_linear 的整型池 + 浮点池；PYADAMAS_NO_RA 门控，
             # 未设置 = 生产默认档，=1 = 旧频次路径/契约 env）。
             "asm_o2_ra2.py",
             # M4 devirt 子轨：-O2 守卫直调/叶子内联（stage0 cpp-final:src/backend/vcall_inline.cpp）
             "asm_o2_devirt.py",
            # M4 下标子轨：-O2 checked 下标 get/set + str 下标内联快路径
            "asm_o2_idx.py",
            "asm_o2_idx_tail.py",
            # P34：list[float] 连续更新窗口的安全双 lane packed 运算（fp_try_window 运行时调用）。
            "asm_o2_fpwin.py",
            # M4 append 子轨：-O2 list.append 内联快路径（stage0 cpp-final:src/backend/inline_containers.cpp
             # gen_append_inline 的 ListAppend 分支；被 asm_emit 的 gen_call_rt 分派调用）。
             "asm_o2_append.py",
             # M4 向量化最小子集：-O2 归约循环模板 A（stage0 backend/vect 的 SSE2/AVX2/AVX-512
             # 三段发射；asm_func.emit_block 块首分派；-O0 零调用）。
             "asm_o2_vec.py",
             "asm_o2_vec2.py",
             "asm_o2_vec3.py",
             # M4 layout：块发射顺序重排（stage0 cpp-final:src/backend/layout.cpp 逐位复刻；
             # emit_func 运行时调用；依赖 asm_o2 的 ASM_OPT2 与 asm_emit 的 block_terminated）。
            "asm_o2_layout.py",
            # P31：离线 PGO 档案/训练探针/布局分支概率（仅显式 PYADAMAS_PGO_* 开启）。
            "asm_pgo.py",
            # M4 pin：形参入口 ABI 寄存器直通（stage0 cpp-final:src/backend/param_pin.cpp 复刻；
             # analyze_func 在命名槽提升前调用）。
             "asm_o2_pin.py",
             # M4 fpslot：-O2 浮点命名槽提升到 xmm8-15 + 调用点 spill/reload
             # （stage0 cpp-final:src/backend/regalloc_scan.cpp hot_fp / regalloc.cpp fp 掩码复刻）。
             "asm_o2_fpslot.py",
             # B02：定宽整数（i8..u64）的 asm 发射（int_fixed.cpp 复刻；被 asm_emit_alu 调用）。
             "asm_emit_alu.py", "asm_emit.py", "asm_func.py", "asm_function_body.py", "asm_data.py", "asm.py",
             # 模块编译链：模块 .s 发射（__pa_init/ready/roots/类导出；入口 main
             # 包装器原样移入）与模块模式状态（MOD_*）。asm.py 之后（函数运行时解析）。
             "asm_mod.py",
             # asm 组入口 main（sys.exit(main())）尾段切出保每段 <=1200 行。
             "asm_main.py"]),
    ("lower", ["lower_base.py", "lower_syntax.py", "lower_base_a.py",
              "lower_builder.py", "lower_ownership.py", "lower_ir.py",
              # 模块链：注解解码表/ann_* 助手/sup_ty 类型面从 lower_ir 尾段
              # 切出（模块源码注解面扩 file 等类型后触发行限）。
              "lower_ir_a.py", "lower_decl.py",
              # lower_decl 尾段（类属性读/存降级）切出保 <=1200 行。
              "lower_decl_a.py",
              "lower_import.py", "lower_native.py",
              # 模块链：deque/range 长度与 rng-首参成员余项从 lower_native 尾段
              # 切出（模块源码接入后触发行限）。
              "lower_native_a.py",
              # T-COV B04：native 成员余项专路径（operator.index/length_hint、os.makedirs、
              # native 表统一实参绑定）；依赖 lower_native 的 mod_* 表与 lower_ir 发射原语。
              "lower_native2.py",
              "lower_json.py",
              "lower_vthread.py",
              "lower_match.py",
              # B03：纯 Python 模块 from-import 收尾段（函数内绑定局部槽 + *args
              # 变长模块函数接口/调用点打包；从 lower_pymod 尾段切出保 <=1200 行）。
              "lower_pymod.py", "lower_pymod_dispatch.py", "lower_pymod_a.py",
              "lower_pymodimp.py", "lower_pymodcls.py", "lower_pymod_methods.py", "lower_cabi_types.py",
              "lower_cimport.py",
              # T-COV covmisc1：原生模块类（datetime/pathlib/re/collections.deque）
              # 构造/方法/属性/模块函数的 rt 直调表（stage0 lower/module + lower/method 口径）；
              # 依赖 lower_native（mod_* 表）与 lower_ir/lower_base 发射原语，被 lower_expr/
              # lower_call/lower_op 调用 —— 放在模块类层之后、lower_expr 之前。
              "lower_natcls.py", "lower_itertools.py",
              # T-COV B12：类方法/构造 ABI 实参绑定（默认值/仅关键字/*args/
              # **kwargs；stage0 bind_args 口径），被 lower_expr 的类预扫描与
              # lower_call 的构造/方法调用点调用 —— 放在 lower_expr 之前。
              "lower_methodargs.py",
              # T-COV B05：多继承基类解析/MRO/布局基类/字段前缀/vtable 合并
              # （自 lower_expr 切出 dataclass 展开段保行限；放在 lower_expr 之前）。
              "lower_inherit.py",
              "lower_enum.py",
              "lower_expr.py", "lower_expr_type.py", "lower_expr_a.py", "lower_expr_gen.py", "lower_expr2.py", "lower_sequence_ops.py", "lower_op.py",
              # 模块链：big/通用 compare/contains/truth/boolop/ifexp 从 lower_op
              # 尾段切出（tuple in / isinstance set 后触发行限）。
              "lower_op_a.py", "lower_op_eq.py", "lower_print.py",
              "lower_op_method.py",
              "lower_op_method_a.py",
              # lower_call 头部（repr(tuple)/str(tuple) 助手 + 构造降级）切出保 <=1200 行。
              "lower_call_b.py", "lower_call.py", "lower_call_c.py", "lower_call_gen.py", "lower_call_a.py",
              "lower_call2.py", "lower_indirect.py", "lower_fill.py",
              "lower_stmt.py", "lower_augassign.py", "lower_stmt_a.py", "lower_stmt_z.py", "lower_raise.py",
              # B02：assert 语句降级（stage0 cpp-final:src/lower/exc.cpp lower_assert）。
              "lower_assert.py",
              "lower_stmt2.py",
              # T-COV covinf：缺注解形参/返回的窄推断（调用点证据 + return 表达式，
              # fail-closed；lower_module_ir 在 precompute 之后调用）。
              "lower_infer.py",
              "lower_infer2.py",
              # cover1：for 迭代续接面（类 __iter__ 返回 generator/list/unknown）、
              # unknown 可迭代 AnyIterList、list(类生成器) 物化、类 __getitem__ 下标、
              # 模块接口前向引用字符串注解。纯新增段，顺序无依赖。
              "lower_for_cls.py",
              "lower_body_analysis.py",
              # 协程返回类型、异步生成器元素及运行期表示。
              "lower_coro.py",
              # 上下文管理器（同步/异步）与异步迭代、异常及提前退出清理。
              "lower_with.py",
              # realign-exc：stage0 cpp-final:src/lower/exc.cpp 异常展开重写的移植段（try/except/finally
              # 降级 + collect_zero_cost_tries 形状判定；selfhost_split_check 同步登记）。
              "lower_exc.py",
              "lower_mod.py", "lower_mod_a.py", "lower_mod2.py",
              # T-COV async/await 最小协程子集（新增段：gen.* 状态机/asyncio
              # run+sleep/gen 元数据侧通道；顺序契约见文件头）。
              "lower_async.py",
              # T-COV covasync3：asyncio 原语实例方法表（Event/Lock/Queue/
              # Semaphore 的注解/类型/rt 直调降级；从 lower_async 尾段切出保行限）。
              "lower_async2.py",
              # T-COV B08：生成器最小子集（yield 状态机/生成器堆帧/for-gen
              # 生成器迭代分支；顺序契约见文件头；依赖 lower_async 的 gen 状态机
              # 骨架与 gen 元数据侧通道）。
              "lower_gen.py",
              # cov-gen2：生成器扩展（元素类型两阶段/挂起原语/yield from 序列/
              # list(gen)/next(gen)/send/生成器方法 compile 对；lower_gen 行限再切）。
              "lower_gen2.py",
              # T-COV-2：嵌套函数/闭包子集（新增段；顺序契约见文件头）。
              "lower_closure.py",
              # T-COV（B13）：isinstance/type/zip/min/max/divmod + 类型名方法。
              "lower_builtin2.py", "lower_builtin2_a.py", "lower_builtin3.py",
              # cov-set：set/frozenset 容器面 + dict 方法余项（新增尾段；
              # 被 lower_expr/lower_op/lower_builtin2/lower_op_method/lower_print/
              # lower_stmt 调用，须排在它们之后）。
              "lower_set.py",
              # M2：stage0 cpp-final:src/lower/borrow.cpp 的只读借用槽细化移植（-O2 lowering
              # 后置精化；被 lower_mod2 的 finalize 段调用；顺序契约见文件头）。
              "lower_borrow.py",
              # M2：stage0 cpp-final:src/lower/list_suffix.cpp（B2 唯一持有者 list 后缀原地
              # 收缩）移植（-O2 lowering 后置精化；lower_borrow 之后、lower_io 之前；
              # 被 lower_mod2 的 finalize 段调用，顺序契约见文件头）。
              "lower_listsuffix.py",
              # M4：lower_base_a 追加 lower_meta_pools_fill（每函数 slot_unknown
              # 历史位 + 基础 vreg maybe-pointer 位池；IR 文本不变，-O0 产物不变），
              # lower_mod2 尾调；lower_stmt 的 store_slot 补 stage0 slot_unknown 置位。
              # T-COV B05：bytes 字面量非 ASCII 原始字节（IR 池 pub/quote 口径）、
              # for 文件对象迭代、pathlib 元素迭代/变长 tuple、f-string 的 Path/容器
              # 格式化转换。依赖 lower_for_cls/lower_stmt/lower_mod2/lower_async2 的
              # 原语（函数调用在模块加载后），放在 lower 组末尾。
              "lower_io.py", "lower_fixed.py",
              # T-COV：subprocess 模块（run 常用关键字 + CompletedProcess
              # 属性面）的降级表/手工实参装配；lower 组尾（表对象已定义）。
              "lower_subprocess.py",
              # B10：推导式（LC/SetComp/DictComp）表达式级降级（stage0
              # cpp-final:src/lower/comp.cpp 同步最小分支复刻）；lower 组尾（依赖前面各段的
              # expr_type/gen_expr/容器/RC 助手，函数调用在模块加载后）。
              "lower_comp.py",
              # 模块编译链：被导入模块的 lower 分支（__pa_init/None/模块名/出口
              # 清理分派/顶层判定；lower 组尾，函数运行时解析）。
              "lower_modmode.py",
              # 模块链：容器元素域转换（bad_elem/promote_container）与实参
              # 绑定统一入口（bind_args 两遍序）——lower 组尾（纯新增段）。
              "lower_promote.py"]),
    # irframe：结构化 IR 框架（IR 文本 <-> Module/Func/Block/Inst 对象模型 +
    # CFG/use-def/字符串池）。ir_optmeta 只给本次编译构造的 IR 附加寄存器、
    # 闭包和字符串元信息。优化遍入口属于 opt_registry，顺序 lower → ir → opt → pc。
    ("ir", ["ir_model.py", "ir_optmeta.py", "ir_flow.py", "ir_calls.py", "ir_ownership.py", "ir_analysis.py", "ir_memoryssa.py", "ir_verify.py",
            "ir_rc_verify.py",
            "ir_frontier.py", "ir_copies.py", "ir_scalar.py", "ir_phi_simplify.py", "ir_replace.py"]),
    # optspike + irframe + tier C + BCE + ILV + inline：IR 文本 ->
    # IR 文本优化 pass（opt-in，默认关；opt_fold.py 是门控入口，opt_licm.py 是 LICM，
    # opt_bce.py 是 while-BCE，opt_ilv.py 是仿射 IV 版本化，opt_inline.py 是
    # 静态小函数内联；都只被 pa_compiler.py 的 --opt= 调用；放在 pc 组之前 =
    # 拼接顺序 lower -> ir -> opt -> pc）。
    # opt 组内顺序 = C++ pass 顺序：fold -> inline -> licm -> ifconv -> ilv -> bce；
    # opt_inline.py 依赖 opt_bce.py 的 bce_ty_heap/bce_rt_name 等文本分析（函数调用在
    # 模块加载后）。追加 opt_ifconv.py（C++ if_convert_accumulators 移植）与
    # opt_pipe.py（-O2 管线框架：PIPE 顺序表 + 驱动 + 报告；放在最后，只依赖注册表）。
    # c：追加 opt_rc.py（C++ cpp-final:src/opt/rc.cpp 的 rc_redundant_pairs/rc_immortal_elide；
    # 复用 opt_bce.py 的文本分析工具，放在 opt_pipe.py 之前）。
    ("opt", ["opt_registry.py", "opt_fold.py", "opt_sccp.py", "opt_gvn.py", "opt_dse.py", "opt_escape.py", "opt_escape_local.py", "opt_licm.py", "opt_bce.py", "opt_ilv.py",
             "opt_inline.py", "opt_selfun.py", "opt_ifconv.py", "opt_fwd.py", "opt_unroll.py",
             "opt_dict.py", "opt_rotate.py", "opt_rc.py", "opt_parity.py", "opt_exc.py",
             "opt_gpromote.py", "opt_vbounds.py", "opt_cse.py", "opt_lptr.py", "opt_and.py",
             "opt_arg.py", "opt_jump.py", "opt_pipe.py"]),
    ("arm", ["asm_aarch64.py"]),
    # T-SPEED：pc_irfast.py = canonical 路径的 IR 文本快加载 + 源文本快扫（新增段；
    # 必须在 pa_compiler 之前，供 compile_canonical 调用）。
    # T-SPEED：pc_irfast.py 热路径微优化（首字符/字符判据替代逐行切片、note 与
    # call 实参快路径、块 insts 缓存）——只改本段实现，不增删段/不改顺序；产物逐字节不变。
    # CLI：pc_cli.py = 自举编译器的用户 CLI（build/run/asm/check/deps/--help）。
    # Native 类完整定义在 pc_native；后续 helper 显式接收实例。
    # 模块编译链：pc_mod.py = 纯 Python stdlib/用户模块的编译驱动（入口 .s 扫
    # 模块符号 -> 递归模块模式发射/汇编/缓存 -> 链接列表）。
    ("pc", ["pc_base.py", "pc_diagnostics.py", "pc_irfast.py", "pc_cli.py", "pc_mod.py", "pc_pkg.py", "pc_pkg_io.py", "pc_pkg_store.py", "pc_lto.py", "pc_win.py", "pc_native.py", "pa_compiler.py", "pc_tail.py"]),
])

# canonical 编译器拼接 = parser（段尾 main 裁掉）+ desugar + asm（段尾 main 裁掉）+ lower + ir + opt + pc（含 main）。
# 前端 desugar（AST -> AST：lambda/genexp/推导式/装饰器/map-filter/slice/big 折叠）插在
# parser 之后、lower 之前，与 stage0「desugar 在 typecheck/lower 之前」同序（对应 src/syntax/desugar*.cpp）。
COMPILER_GROUPS = ("parser", "desugar", "facts", "asm", "lower", "ir", "opt", "arm", "pc")
# 拼进单文件后不能保留「从组内拆分段导入」的模块级 import（parser 已在前文定义同符号）；
# 组名 -> 需删除的行前缀。stdlib import（sys/dataclasses/os.path）保留。
COMPILER_STRIP_IMPORTS = {"desugar": ("from parser import",)}
MAIN_MARK = 'def main() -> int:'


# A native-only declaration is kept as a comment through CPython AST
# validation. Expand exactly one complete line, without changing line numbers.
JOBS_ABI = os.path.join(ROOT, "bootstrap", "_pa_jobs.cpya")
JOBS_IMPORT = "cimport _pa_jobs as pa_jobs"


def native_source(text):
    marker = NL + "#" + JOBS_IMPORT + NL
    if text.count(marker) > 1:
        raise ValueError("duplicate process binding")
    return text.replace(marker, NL + JOBS_IMPORT + NL)


def group_files(name):
    if name not in GROUPS:
        raise KeyError("unknown selfhost group: " + name)
    return list(GROUPS[name])


def group_paths(name, selfhost=SELFHOST):
    return [source_path(f, selfhost) for f in group_files(name)]


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def ensure_nl(text):
    if text and not text.endswith(NL):
        return text + NL
    return text


def cut_tail_main(text):
    """裁掉从最后一个 `def main() -> int:` 起（含其后的入口调用）到文件尾。"""
    lines = text.split(NL)
    if lines and lines[-1] == "":
        lines = lines[:-1]
    for i, ln in enumerate(lines):
        if ln == MAIN_MARK:
            return NL.join(lines[:i]) + NL
    return text

def load_ir_reference(parts=()):
    """One fresh Python oracle per call. Keep pass prerequisites explicit."""
    namespace = {}
    for logical in (*group_files("shared"), *group_files("facts"), "ir_model.py",
                    "ir_flow.py", "ir_calls.py", "ir_ownership.py", "ir_analysis.py", "ir_memoryssa.py", "ir_verify.py",
                    "ir_rc_verify.py",
                    "ir_frontier.py", "ir_copies.py", "ir_scalar.py", "ir_phi_simplify.py", "ir_replace.py", *parts):
        exec(compile(read_text(source_path(logical)), logical, "exec"), namespace)
    return namespace



def group_text(name, cut_main=False, *, standalone=True):
    # A standalone parser, IR harness or assembler needs its vocabulary.
    # A complete compiler links it just once, before its first consumer.
    parts = []
    if standalone and name in ("parser", "asm", "ir"):
        parts.append(group_text("shared"))
    if standalone and name in ("asm", "ir", "lower"):
        parts.append(group_text("facts"))
    for f in group_files(name):
        text = read_text(source_path(f))
        if cut_main:
            text = cut_tail_main(text)
        parts.append(ensure_nl(text))
    return "".join(parts)

def strip_import_lines(text, prefixes):
    """删除行首（忽略缩进）命中 prefixes 的整行；用于 compiler 单文件拼接。"""
    if not prefixes:
        return text
    out = []
    for ln in text.split(NL):
        s = ln.lstrip()
        hit = False
        for p in prefixes:
            if s.startswith(p):
                hit = True
                break
        if not hit:
            out.append(ln)
    return NL.join(out)


def stage_jobs_abi(directory):
    import shutil
    shutil.copyfile(JOBS_ABI, os.path.join(directory, "_pa_jobs.cpya"))


def compiler_text(extra_srcs=None, *, native=True):
    parts = [group_text("shared")]
    for name in COMPILER_GROUPS:
        if name == "pc" and extra_srcs:
            # --extra-src 契约（bootstrap_fixedpoint2）：插在 lower 与 pc 之间，裁尾 main。
            for p in extra_srcs:
                parts.append(ensure_nl(cut_tail_main(read_text(p))))
        text = group_text(name, cut_main=(name in ("parser", "asm")), standalone=False)
        parts.append(ensure_nl(strip_import_lines(text, COMPILER_STRIP_IMPORTS.get(name, ()))))
    return native_source("".join(parts)) if native else "".join(parts)


def asm_ir_text():
    return group_text("asm")


def frontend_text():
    return read_text(source_path("frontend.py"))


# 段头块标记（与 tools/selfhost_split_check.py 一致）。
SPLIT_START_PREFIX = "# ── R43-SPLIT-HEADER 开始"


def strip_split_headers(text):
    """删除文本中的全部 R43-SPLIT-HEADER 块（含缩进版），返回纯原文件文本。"""
    out = []
    inside = False
    for ln in text.splitlines(keepends=True):
        s = ln.strip()
        if not inside and s.startswith(SPLIT_START_PREFIX):
            inside = True
            continue
        if inside:
            if s.endswith("R43-SPLIT-HEADER 结束 ──"):
                inside = False
            continue
        out.append(ln)
    return "".join(out)


def group_plain_text(name):
    """整组拼接后剥掉 R43 段头 = 拆分前的原文件（逐字节；行号与原文一致）。"""
    return "".join(strip_split_headers(read_text(source_path(f)))
                   for f in group_files(name))


def plain_file_names():
    """分析工具用的逻辑文件：拆分组 -> 原文件名。"""
    return collections.OrderedDict([
        ("lexer", "lexer.py"),
        ("parser", "parser.py"),
        ("desugar", "desugar.py"),
        ("typecheck", "typecheck.py"),
        ("asm", "asm.py"),
        ("lower", "lower.py"),
        ("pc", "pa_compiler.py"),
    ])


def emit_plain_modules(outdir):
    """把各组拼回原文件（剥段头）写到 outdir：供 R43 前的逐文件 AST/行号分析工具使用。"""
    paths = []
    for group, name in plain_file_names().items():
        p = os.path.join(outdir, name)
        write_text(p, group_plain_text(group))
        paths.append(p)
    return paths


def module_texts():
    """module-build（from X import）用的整模块文本：拆分前的原文件内容 + 段头注释。"""
    return collections.OrderedDict([
        ("lexer", group_text("lexer")),
        ("parser", group_text("parser")),
        ("desugar", group_text("desugar")),
        ("typecheck", group_text("typecheck")),
        ("frontend", frontend_text()),
    ])


def emit_modules(outdir):
    paths = []
    for name, text in module_texts().items():
        p = os.path.join(outdir, name + ".py")
        write_text(p, text)
        paths.append(p)
    return paths


def main(argv=None):
    ap = argparse.ArgumentParser(description="selfhost 拼接顺序单一事实来源（R43）")
    ap.add_argument("--group", help="打印组内显式文件列表（相对仓库根，一行一个）")
    ap.add_argument("--emit", choices=["compiler", "asm_ir"], help="打印拼接源码到 stdout")
    ap.add_argument("--emit-modules", metavar="DIR", help="生成 module-build 用的整模块文件")
    ap.add_argument("--extra-src", action="append", default=[], metavar="PATH",
                    help="--emit compiler 时在 lower 与 pc 之间插入的额外源码（裁尾 main）")
    ap.add_argument("--abi-dir", help="在编译器源码同目录写入 Linux 进程声明")
    ap.add_argument("--list", action="store_true", help="列出所有组及文件")
    args = ap.parse_args(argv)
    if args.group:
        for f in group_files(args.group):
            print(os.path.relpath(source_path(f), ROOT))
        return 0
    if args.emit:
        text = (compiler_text(args.extra_src) if args.emit == "compiler"
                else asm_ir_text())
        if args.emit == "compiler" and args.abi_dir:
            stage_jobs_abi(args.abi_dir)
        sys.stdout.write(text)
        return 0
    if args.emit_modules:
        emit_modules(args.emit_modules)
        return 0
    if args.list:
        for name, files in GROUPS.items():
            print("%-10s %s" % (name, " ".join(files)))
        return 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
