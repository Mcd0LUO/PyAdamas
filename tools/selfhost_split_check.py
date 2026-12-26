#!/usr/bin/env python3
"""tools/selfhost_split_check.py —— 自举源拆分等价性校验（R43 全量拆分版）。

背景：R39 把 asm.py / lower.py 拆成多段；R43 按「每文件 <=1200 行」硬限把 selfhost/
全部 .py 机械切片（纯文本按原行序切分 + 每段至少 5 行 R43-SPLIT-HEADER 契约注释块，无逻辑改动）。
所有 harness 用 tools/selfhost_manifest.py 的显式文件列表按序 cat 拼接（禁止 glob 排序）。

本工具不调用 stage0、不构建，只做四项静态校验：
  1) 顺序契约：每个拆分段头部必须有 R43-SPLIT-HEADER 块且含「顺序契约：」行；
  2) 行数硬限：每个拆分段 <= 1200 行（与 tests/check_size.sh 同口径）；
  3) 逆变换：剥离各段头块后按显式顺序拼接，必须与基线逐字节相同
     （sha256 相等；等价于「除文件名/头注释外按行序完全一致」）。2026-12-19
     净仓重建后基线为根提交 a1ab4cd 的当前拆分段拼接；历史 R39/R43 基线
     72e5bb81 已归档到仓库外；后续改动记录在 POST_SPLIT_EDITS 指纹白名单；
  4) 顶层符号：基线符号须原序保留；已登记的导入表迁移另核对声明块和记录字段。

用法：python3 tools/selfhost_split_check.py [--quiet]
退出码：0 = 全部等价；1 = 不等价；2 = 环境/文件缺失。
"""
import argparse
import ast
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from compiler_layout import source_path
from selfhost_manifest import group_files
SELFHOST = os.path.join(ROOT, "src")
NL = chr(10)

# 段头块标记（与；校验时两种都整块删除）。
R43_START = "# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──"
R43_END = "# ── R43-SPLIT-HEADER 结束 ──"
R39_START = "# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──"
R39_END = "# ── R39-SPLIT-HEADER 结束 ──"
FILE_LIMIT = 1200

# 2026-12-19 净仓重建后的根提交；历史基线 72e5bb81 已归档到仓库外。
# 新仓库以根提交中的拆分段拼接结果作为基线，后续改动继续走 POST_SPLIT_EDITS 指纹。
BASELINE_REV = "a1ab4cd"

# 最后一列固定为根提交的分片，当前文件顺序只从生产清单读取。
GROUPS = [
    ("parser", BASELINE_REV, "parser.py", None,
     ["parser.py", "parser_parse.py", "parser_atom.py"]),
    ("desugar", BASELINE_REV, "desugar.py", None,
     ["desugar.py", "desugar_class.py"]),
    ("typecheck", BASELINE_REV, "typecheck.py", None,
     ["typecheck.py", "tc_decl.py", "tc_stmt.py", "tc_expr.py", "tc_main.py"]),
    ("asm", BASELINE_REV, "asm.py",
     ["asm_parse.py", "asm_analysis.py", "asm_emit.py", "asm.py"],
     # 根提交的生产清单包含定宽发射，布局和寄存器提升在向量化之后。
     ["asm_abi.py", "asm_parse_meta.py", "asm_parse.py", "asm_sort.py", "asm_emit_fixed.py", "asm_analysis.py",
      "asm_o2a.py", "asm_win64.py", "asm_o2.py", "asm_nn.py", "asm_o2_ra.py", "asm_o2_ra2.py",
      "asm_o2_devirt.py", "asm_o2_idx.py", "asm_o2_append.py", "asm_o2_vec.py", "asm_o2_vec2.py",
      "asm_o2_layout.py", "asm_o2_pin.py", "asm_o2_fpslot.py",
      "asm_emit_alu.py", "asm_emit.py", "asm_func.py", "asm_data.py", "asm.py",
      # 模块编译链：模块 .s 发射段（asm.py 之后；函数运行时解析）。
      "asm_mod.py",
      # asm 组入口 main 尾段切出（保每段 <=1200 行）。
      "asm_main.py"]),
    ("lower", BASELINE_REV, "lower.py",
     ["lower_base.py", "lower_expr.py", "lower_stmt.py"],
     [
      "lower_base.py",
      "lower_base_a.py",
      "lower_ir.py",
      "lower_ir_a.py",
      "lower_decl.py",
      "lower_decl_a.py",
      "lower_import.py",
      "lower_native.py",
      "lower_native_a.py",
      "lower_native2.py",
      "lower_json.py",
      "lower_vthread.py",
      "lower_match.py",
      "lower_pymod.py",
      "lower_pymod_a.py",
      "lower_pymodimp.py",
      "lower_pymodcls.py",
      "lower_cimport.py",
      "lower_natcls.py",
      "lower_itertools.py",
      "lower_methodargs.py",
      "lower_inherit.py",
      "lower_enum.py",
      "lower_expr.py",
      "lower_expr_a.py",
      "lower_expr2.py",
      "lower_op.py",
      "lower_op_a.py",
      "lower_op_eq.py",
      "lower_print.py",
      "lower_op_method.py",
      "lower_op_method_a.py",
      "lower_call_b.py",
      "lower_call.py",
      "lower_call_c.py",
      "lower_call_a.py",
      "lower_call2.py",
      "lower_fill.py",
      "lower_stmt.py",
      "lower_stmt_a.py",
      "lower_stmt_z.py",
      "lower_raise.py",
      "lower_assert.py",
      "lower_stmt2.py",
      "lower_infer.py",
      "lower_infer2.py",
      "lower_for_cls.py",
      "lower_coro.py",
      "lower_with.py",
      "lower_exc.py",
      "lower_mod.py",
      "lower_mod_a.py",
      "lower_mod2.py",
      "lower_async.py",
      "lower_async2.py",
      "lower_gen.py",
      "lower_gen2.py",
      "lower_closure.py",
      "lower_builtin2.py",
      "lower_builtin2_a.py",
      "lower_builtin3.py",
      "lower_set.py",
      "lower_borrow.py",
      "lower_listsuffix.py",
      "lower_io.py",
      "lower_fixed.py",
      "lower_subprocess.py",
      "lower_comp.py",
      "lower_modmode.py",
      "lower_promote.py",
     ]),
    ("pa_compiler", BASELINE_REV, "pa_compiler.py", None,
     # pc_cli.py = 自举编译器用户 CLI（build/run/asm/check/deps/--help）。
     # 与清单保持同序；Native 类已不跨片。
     # 模块编译链：pc_mod.py（模块符号闭包 -> 递归模块模式发射/汇编/缓存）。
     ["pc_base.py", "pc_irfast.py", "pc_cli.py", "pc_mod.py", "pc_win.py", "pc_native.py", "pa_compiler.py", "pc_tail.py"]),
]

# 拆分迁移审计的**已知后置改动**白名单：组名 -> (原因, 重建内容 sha256[:16])。
# 拆分段在 split 之后发生合法逻辑改动时，逐条登记最终内容指纹（review 可见）；
# 这样本工具仍能在「拆分未被重排」上给出信号，而不是因正常开发永久失败。
# 各组原因按最后修改轮次追加；元组的最后一项恒为当前重建内容的 sha256[:16]。
POST_SPLIT_EDITS = {
    "desugar": ("R64 desugar 集成：desugar_module(dc=0) 只做语法级脱糖（lambda/推导式/装饰器；dataclass 展开归 lower），合成 FUNCDEF 补完整 args_info（否则方法 ABI 误判无 self）",
                  "R68 qdebt: lambda 合成 FUNCDEF/Return 节点带源码行"
                  "（lower 形参序言/语句 mark 的行注记）",
                  "R85: 保留 Callable 参数注解节点",
                  "R86: 保留 lambda 默认值，处理字段工厂和数据类转换",
                  "R87: 复制浮点字面量的原始精度文本",
                  "7941d501d44168b8",
                  "R89 全覆盖：装饰器语义与函数值重绑定",
                  "1d18752ff523c2ab",
                  "R97: 按实际使用收集数据类导入，延迟调用注解查询",
                  "a479eec5dbac3d23",
                  "R146: 共用节点参数提取并按序查找分组",
                  "4664b045548ca26f",
                  "R146: AST 审核局部布尔标记和稳定长度循环",
                  "6966a34a017cd3b7",
                  "R146: 直接遍历、前后缀判断及布尔返回简化",
                  "0dd1f48a9cf7ce48",
                  "R146: 简化容器和字符串条件",
                  "80f6f9f285e5b7fc",
                  "R146: 清空标量列表",
                  "注释整理：移除轮次标签并修正旧 C++ 引用",
                  "79e921d06abbef65",
                  "脱糖传递源路径以解析本地导入，数据类展开独立分片",
                  "83d250e2376a2cd4",
                  "单体拼合消歧：脱糖的 name_of 和 has_group 使用 desugar_ 前缀",
                  "3c356674d9063b51"),
    "pa_compiler": ("R44 optspike: --opt=fold 门控 + opt_apply/opt_report 调用"
                     "（docs/arch/97-r44-optspike.md）；R46 licm: --opt=licm|all 门控"
                     "（docs/arch/99-r46-licm.md）；R46 pymod: canonical 契约开关/模块接入"
                     "（docs/arch/97-r43-r44-results.md）；R47 bce: --opt=bce 门控"
                     "（docs/arch/101-r47-bce.md）；R49 ilv: --opt=ilv 门控；"
                     "R49 modclass3: canonical 注册模块类名进 CLASS_TYPE_NAMES（asm 帧记录/槽按堆对象分类）；"
                     "R50 inline: --opt=inline 门控（docs/arch/103-r50-inline.md）",
                     "6b6fabe6ce63e6f1；R55 cover2: asm 类元数据自有字段口径（CLASSES.own_fields）；"
                     "R56 optpipe: --opt=ifconv|pipe、--opt-level=1|2、--opt-report|--opt-strict "
                     "（docs/arch/123-r56-optpipe.md）；"

                     "R56 T-COV-2: canonical 路径在 analyze_func 前调 mark_env_funcs（堆闭包 env 槽）",
                     "R57 T-COV covasync2: canonical 传入 lower_gen_meta()/lower_gen_func_flags()" "并在 analyze 前 apply_gen_meta（gen 帧元数据）",
                     "R59 T-SPEED: pc 组新增 pc_irfast.py（canonical 路径 IR 文本快加载 + 源文本快扫；compile_canonical 改调、保留 PC_IRFAST_ON=0 旧路径）",
                     "R59 m4-parity fix: irf_load_module 补 type_tags/ASM_TYPE_TAGS 进程内交接"
                     "（快加载路径绕过 asm.parse_ir 会让 lang_gaps 的 ptag 发射静默失效）",
                     "优化请求显式指定 lowering 档位，--lower-opt=N 仅覆盖降级档位。",
                     "R61 M2 envslot: --opt=* 把 lower 的每函数闭包形态（env_slot/cells 非空）"
                     "经 ir_set_opt_meta 第四/五参交给 IR 框架（ir_optmeta.closure_flag）",
                     "7941e250df7ab8f1；R62 T-COV B12/B17: 调用点实参绑定"
                     "（关键字/默认值/*args/**kwargs/Starred 展开）+ sorted(key=)/"
                     "list.sort(key=) 键表（lower→IR 接线）",
                     "R64 canonical desugar 拼接: compile_canonical 在 parse_source 后调 desugar_module"
                     "（manifest COMPILER_GROUPS 新插 desugar 组，序 parser→desugar→asm→lower；"
                     "lambda/genexp/装饰器面接入 canonical；未改 lower 语义）",
                     "R64 desugar 集成: compile_canonical 调 desugar_module(mod, 0)（只做语法级脱糖，dataclass 归 lower 类语义）",
                     "R65 T-SPEED: pa_compiler CLI 增 batch 子命令（single-process 多文件 canonical；canonical harness 预批处理用）",
                     "R66 T-SPEED: pc_irfast.py IR 快加载热路径减切片/减调用（irf_inst 首字符单取 + "
                     "list.new/tuple.new 改首字符判断后再切片、irf_inst_line note 两层快路径、"
                     "块循环字符判据 + 当前块 insts 缓存 cur、call.rt 空实参/单实参快路径、"
                     "irf_call_args 单实参快路径），产物逐字节不变",
                     "6643adc9dd0519d9",
                     "R68 IRHANDOFF（路线 B）: compile_canonical 交接点 —— lower 后 "
                     "ir_handoff_begin() 决策（PYADAMAS_IR_HANDOFF / CANON_IR_TEXT，默认关 / 落盘）→ "
                     "ir_handoff_take()（交接开时 irf_from_lower(lower 池) 直构 Module，否则等价旧路径）；"
                     ".ir 落盘改由 canon_ir_text_on() 门控（默认 1 逐字节不变）；同轮 pc_irfast.py "
                     "增 irf_from_lower/ir_handoff_* 开关与适配器（产物逐字节不变）",
                     "917c152e9149cce7",
                     "R69 IRHANDOFF 翻默认（A1 生产路径）：IRHANDOFF_ON 默认 0->1，"
                     "PYADAMAS_IR_HANDOFF=0 回退旧文本路径；CANON_IR_TEXT 保持默认 1（.ir 仍落盘）；"
                     "CANON_IR_TEXT=0 为生产形态 A2。默认路径产物与回退路径逐字节相同",
                     "R72 M4 debug_origin：pc_irfast 的 Inst 构造点显式传 origin=-1"
                     "（asm 侧由 opt 管线进程内池回填；IR 文本不可见）",
                     "R72 CLI：pc 组新增 pc_cli.py（自举编译器用户 CLI：build/run/asm/check/deps/"
                     "--help/--version；as/cc 走 os.system，rt.o/as/cc 可环境覆盖；-O1/-O2 与未知参数"
                     "一律 fail-closed）；pa_compiler.py 的 main 改调 cli_main + cli_usage（原 usage "
                     "文本移入新段、行限保持 1200）；L5 splice 的 full driver 前置 cli 分派并把 check "
                     "探针改名 check_probe。canonical 发射路径零改动（572 逐字节不变）",
               "R73 P0 type_tags: pc_irfast 的 type_tags 进程内交接改取 lower.type_tags"
               "（R59 lang_gaps 判定 + 生产按需开两种来源；IR 快加载/文本路径同源），"
               "契约档（TYPE_TAGS=0）产物逐字节不变",
                     "R73 模块编译链：pc 组新增 pc_mod.py 段（纯 Python stdlib/用户模块："
                     "入口 .s 模块符号闭包 -> 递归模块模式 canonical 发射 -> as -> 内容哈希"
                     "缓存 -> 链接列表；fail-closed rc=3）；pc_cli.py build/run/check 接入"
                     "模块链（cli_link 改对象列表）、入口编译 mod_canon_begin()；"
                     "pa_compiler.compile_canonical 签名/主路径零改动（1200 行不变）",
              "R75: IR 快速加载支持 super 动态分派",
              "R76: 自举 CLI 两档模块闭包、安装路径、标签协商与缓存隔离",
              "R77: CLI 标准库 C 绑定链接、声明指纹与缓存热重链、IR 快加载",
              "R79: 线程隔离设置纳入模块缓存键",
              "R84: 检查模式可返回真实依赖闭包入口",
              "R87: 快速源扫描登记函数内类布局并保留顺序核对",
              "R88: 泛型名预扫描及本地 C 声明目录",
              "R89: 结构布局元数据与快速字段解析",
              "d11b79d592d2846d",
              "R89 全覆盖：跨模块继承、动态实参元数据及调用栈",
              "b321c606e6a7316b",
              "R95: 独立进程并行解码、分片及有序收集",
              "fdb631c02c6ff741",
              "R96: 分进程预降级调度、独立结果直接交接和顺序合并",
              "0d83ae2c3518a2b4",
              "R97: 按顶层声明并行词法和语法分析、顺序恢复语法树",
              "0bb58cefa28f7b52",
              "R100: 隔离常驻构建与逐请求状态返回",
              "5721064ac931e1e7",
              "R101: 可选的最终 LLD 链接（不影响汇编参数）",
              "aa4979a2aefbb312",
              "R102: 逐键模块单生产者及已预检的 LLD 链接计划",
              "3e0230c625e2e3db",
              "R103: O2 结构化交接与默认工具进程直启",
              "218bbf398671c852",
              "R105: 显式构建上下文、文件级交接与依赖 ABI 隔离",
              "6979a2c4e3899dda",
              "R106: 降级结果持有类布局、导入与函数帧事实",
              "6f35428fd7652e09",
              "R107: 模块级目标类型、ABI 标记与共享表示规则",
              "2e49206028ad6936",
              "R108: 模块身份、输出计划与发射游标隔离",
              "25947fb5f8f54ea9",
              "R109: 优化遍工作区与模块统计隔离",
              "023babfd0c4ade47",
              "R121: 普通输出语义与规范化兼容驱动",
              "274af5e9ea44482c",
              "R139: 将历史 canonical 序列化标志传递到后端",
              "903f52e862c1b867",
              "R145: 模块缓存加入动态标量接收版本",
              "ca4edc9a188e8f54",
              "R145: Win64 目标 --target=win64 及原生 Windows 宿主驱动适配",
              "9e6990233c4795d3",
              "R146: CLI 子命令按字面量分派",
              "e73ad8b5f90194c0",
              "R146 P2: 驱动选项布尔化、路径搜索与诊断格式",
              "a9a22c6839d3319c",
              "R146: AST 审核局部布尔标记和稳定长度循环",
              "b57081ef65a66ae7",
              "R146: 直接遍历、前后缀判断及布尔返回简化",
              "fac427e48350bd11",
              "R146: 简化容器和字符串条件",
              "ea116115ec7704f8",
              "R146: 函数推断和方法别名标记使用具名记录",
              "注释整理：移除轮次标签并修正旧 C++ 引用",
              "目标描述表：通用 TargetSpec 与驱动分派",
              "1b4e4a3cb927363b",
              "将编译单元路径传递给脱糖入口",
              "6c26ced5e5b631d4",
              "规范入口选择输出策略，经 IR 模块传至后端",
              "08a1ce98c4861266",
              "并行降级调度使用当前模块父函数信息和导入上下文",
              "82c029016f850525",
              "MinGW 自动链接 CRT，不再为显式 link(c) 额外寻找不存在的 libc",
              "691e5f643e64b3c5",
              "AST 访问器归 Lower，驱动负责档位同步和 O0 验证",
              "4e414e4c502d266c",
              "共享编译交接、按架构选择发射器和 Linux AArch64 工具链",
              "7cdc4467c84fbab8",
              "请求级配置、CLI 档位和显式目标；独立 Native 分片",
              "e84ed74d5c68972f",
              "统一独立与生产降级配置入口，语义分析前注入请求策略",
              "0ab875e81a9754d3",
              "OptOptions 显式传入驱动，标准库解析、缓存键和链接共用同一请求路径",
              "cb53ca90c23b1e77",
              "Lower 和 IR 指令直接投影至后端；显式优化链无需回读文本",
              "5e1bf1e5045778fe",
              "并行函数包统一按结构化字段延迟物化",
              "04e42b3a890b36c2",
              "按目标限制标量 SSA 为 x86-64",
              "24e5747868e0b48d",
              "P12: structured source errors, snapshots and pass-prefix control",
              "56abeeb5c02d87a3",
              "Module cache distinguishes register allocation policy and presence",
              "d0aac9a89c3c43e1",
              "P17: scan the normalized parser snapshot once",
              "ec4ad20a9e6fc64b",
              "Independent O3 driver: -O3/--opt-level=3/--opt=pipe3 set level=3, opt2=1 and passes=pipe3; dynamic opt_pipeline_plan pass limit; module cache key includes passes/opt2; CLI/build-batch/help and unsupported-level checks",
              "278105ee6bebb496",
              "LTO entry path normalization (abspath comparison) and closed-world init allowlist for compiler-generated __package__ str global (alongside __name__/__file__) so module metadata globals do not silently disable LTO",
              "b1feae8e4c14d8e1",
              "LTO __file__ 初始化精确放行 __file__ 由 pa_os_path_abspath(const.str) 生成 filestr 及配套 pa_rc_mark/pa_rc_temp/pa_rc_cleanup 临时栈保护序列（纯路径归一化与引用计数保护，不执行用户代码）",
              "0cf6be5160ac5e6c",
              "Win64 非 ASCII 输出路径链接：先链到 ASCII 临时目录再用宽字符 os.rename 改名",
              "f5e1da5b31aadc89",
              "canonical 汇编序列化路径不注入新的 list 入口诊断，保留既有优化形状",
              "4462dfa0a877c4ad",
              "模块源码解析与 lower 本地查找同口径：从导入方目录逐级向上查找包/模块",
              "56b2cfef180e4c8f",
              "循环模块导入构建期 fail-closed 拒绝并报告环路径",
              "17ba8e9f67466e82",
              "诊断：推断阶段 fail_line 透传为 ifexp 等错误的源码行范围",
              "a72c308e426f75d8",
              "Windows 模块缓存锁：pa_jobs_win.c 用 LockFileEx 实现 flock，mod.py 在 Win32 锁同级 .lock 文件实现单生产者",
              "b484210b7b0ec5b9"),
    # realign-misc：weakref 底层原语的内建名/返回类型登记（typecheck 组此前
    # 与 72e5bb81 基线逐字节相同，这是该组第一条后置改动）。
    "typecheck": ("R75 realign-misc: tc_decl.builtin_names 补 _weakref_new/_weakref_get/"
                  "_weakref_count（stage0 typecheck/builtin.cpp 与 is_builtin_callable 登记）；"
                  "tc_main.builtin_ty 补 _weakref_count -> int（_weakref_new/_weakref_get 的"
                  "unknown 返回由默认域覆盖）",
                  "d065f94fb00df435",
                  "R145: Win64 下 src_dir 支持反斜杠路径分隔符",
                  "82eb5de4a5952cfb",
                  "R146: 类型成员判断与字面量模式分派",
                  "b6305fc259a44a3f",
                  "R146: 类型检查谓词返回 bool",
                  "91333a9a2143dcca",
                  "R146: AST 审核局部布尔标记和稳定长度循环",
                  "0da697531c3d9dc2",
                  "R146: 直接遍历、前后缀判断及布尔返回简化",
                  "b64b46f9260554ed",
                  "R146: 简化容器和字符串条件",
                  "注释整理：移除轮次标签并修正旧 C++ 引用",
                  "efd066d1e157f3b5"),
    # gateway：lower 组新增 lower_native.py 段（native 模块成员表 + import/
    # from-import 降级），并接入 lower_mod/lower_expr/lower_call。
    # pymod：lower 组新增 lower_pymod.py 段（纯 Python stdlib 源模块编译管线：
    # import.module + extern 全局 + 函数值间接调用）+ lower_mod/expr/call/ir 接入。
    # P0（p0ir）：模块级 except-as unknown 全局 + 模块 main 出口
    # release_heap_slots；for-range 循环水位；空 list 洞细化（refine walker
    # 从 lower_mod 移到 lower_op 以保持 <=1200 行）；list[unknown] coerce。
    "lower": ("R45 gateway + R46 pymod: lower_native.py + lower_pymod.py（纯 Python"
               "模块编译管线）接入 lower_mod/expr/call/ir；R48 modclass: lower_pymodcls.py"
              "（模块类布局/方法表/构造与方法降级）接入 lower_base/ir/expr/call/stmt/op；"
              "R48 P0: except-as unknown 全局/for-range 水位/空 list 洞细化/list[unknown] coerce；"
               "R49 P0: 裸容器注解 list[unknown] 接口口径 + 具体容器 -> list[unknown] 无指令 coerce + is/is not（mov/折叠）+ 新增 lower_fill.py（while append 填充惯用法）；"
               "R49 modclass3: from-import 纯 Python 模块成员/嵌套容器与 dict 打印/模块类注解/"
               "模块级 for 推断/容器洞 coerce/print sep-end-flush/issubclass 折叠；"
               "拆分新增 lower_print.py/lower_op_method.py/lower_mod2.py（<=1200 行硬限）；"
               "R50 with1: 非空 list 字面量 typed literal（目标存储类型 want，元素按 want coerce；"
               "裸 list 注解 want=list[unknown] 的 IR 口径）；新增 lower_with.py（R50 With 语句降级："
               "__enter__/__exit__ 正常 + setjmp 异常路径、文件对象 pa_file_close、早退 handler_discard）；"
               "R51 tag1: gen_try_zc 置 has_handlers（零开销 try 也走老路径的槽提升 hazard 门禁，"
               "stage0 lower.cpp 同口径）；"
               "R52 cover1: 新增 lower_for_cls.py 段（for 迭代续接：类 __iter__ 返回 generator/list/str/bytes/tuple/unknown；"
               "unknown 可迭代 AnyIterList；list(类生成器) 物化；类 __getitem__/__setitem__ 下标；"
               "unknown 槽 slot_owned 出口释放；模块接口前向引用字符串注解/跨模块类名/常量名默认值）",
               "R55 cover2: 单继承（字段拼接/方法覆盖/vtable 继承/sealed 直调）+ 平自定义异常类"
               "（pa_exc_register/按名 raise/except 匹配）+ 零开销 finally 早退（fin.early 重排）"
               "+ break/continue 穿保护区的 cleanup；新增 lower_expr2.py 段（lower_expr.py 超行限切尾）；"
               "R56 covmod: 序列重复/拼接、dict |、range 值域、str/bytes/list 增量赋值、"
               "dict.get(k,default)、list[unknown] 洞细化、while copy-range 惯用法（pa_list_copy_range）；"
               "R56 covunk: 裸 list 注解洞填充/list[unknown] 迭代/B17 数值内建（sum f64/round/big pow_mod）"
               "+ devirt 窄子集；lower_call 尾段切出 lower_call2.py（<=1200 行硬限）；"
               "R56 T-COV-2: 新增 lower_closure.py 段（嵌套函数 + 堆闭包子集：函数下标按 stage0"
               "编译顺序 DFS 预计算、嵌套 def 局部 func 槽绑定、函数体内自引用 func.addr、"
               "同名 def 跨作用域/分支的间接调用口径；cell 创建/读写、env 槽、func.code + "
               "pa_closure_new 闭包构造、捕获名字典序 env 顺序；Node 对象不比较，嵌套 def 捕获"

               "表按语句序游标对应——pa 子集不允许类实例比较，自举编译自身必须避开）",
               "表按语句序游标对应——pa 子集不允许类实例比较，自举编译自身必须避开）；"
               "R57 T-OPT: VREG_POOL/lower_vreg_sizes（每函数真实 vreg_ty.size() 口径，"
               "含 lower 期 erase 指令后的幽灵 vreg）与 has_handlers 池同机制进程内交接；"
               "R57c T-OPT rc: STRBYTES_POOL/lower_str_bytes（字符串池 is_bytes 标志进程内"
               "交接；canonical IR dump 不打印，rc_immortal_elide 的 char_tab_const 需要）；"
               "R57 T-COV: 内建 dict()/dict(d)、dict.items/keys/values、divmod、isinstance/type 折叠、"
               "bytes 比较、sorted(list[tuple])、裸 list 返回洞定型（vect_stride_scatter 旧账）、"
               "lower_call/lower_expr 尾段切出 lower_call2/lower_expr2；covinf: lower_infer.py 窄推断；"
               "strict: cov_precheck_module fail-closed 预扫 + 无 __init__ 构造拒绝；"
               "covmisc1: 新增 lower_natcls.py 段（原生模块类 datetime/pathlib/re/deque 的构造/"
               "方法/属性/模块函数 rt 直调表）+ is_heap/sup_ty/coerce/print/str/Path-division/"
               "from-import 接线；lower_mod/lower_expr/lower_call 尾段再切（保持每段 <=1200 行）；"
               "R58 T-COV（B13）: 新增 lower_builtin2.py 段（zip 值形态/星号、min/max 单 iterable·"
               "多实参·key=len、类型名 from_bytes·fromhex、类实例 __call__；元组解包赋值 + 元组"
               "目标的作用域/全局扫描；divmod/isinstance/type 与 master R57 实现并存，分派以 master 优先）",
               "R58 covexcept: 富异常语义（raise from/__cause__/e.args/type(e).__name__/富异常类/多参 raise 余项）+ 5 canonical 用例；lower 尾段跨段挪移（行限）",
               "R59 T-COV B08: 新增 lower_gen.py 段（module 级生成器 def 的 yield 状态机/"
               "生成器堆帧/for-gen 生成器迭代分支：lower_yield+emit_yield、"
               "compile_suspendable_function(frame_kind=0) 复刻；与协程同占双函数槽，"
               "fn_gen 区分种类）+ for-gen retype/所有权口径修复 + gen.yield 终止指令 + "
               "infer_stmt/infer_module_globals 的 for-gen 循环变量元素类型 + "
               "yield 值 await/嵌套 yield/同块 return 死代码的 fail-closed 判定 + "
               "body 降级后帧槽二次校验",
                "R59 B07 async: asyncio 模块成员表（call_asyncio 全表 + from-import 绑定类型）；async 方法（prescan 双函数槽/vtable 指向创建包装/compile_coro_pair 共用状态机）；await 放宽到 coroutine/task/future（gen.sent 堆结果进临时栈）；Task/Future done/cancel/cancelled 方法；is_heap 收 task[T]/future[T]/asyncio.*",
               "R59 T-COV cov-unk: unknown 值域（len→pa_any_len、未知函数值动态调用、混合字面量 list[unknown]、list[unknown] 下标/in、裸容器注解洞按调用点填、unknown 形参/返回推断）",
                "R59 m4-parity: lang_gaps（dataclass 触发/入口 enable/类方法登记/dataclasses import 全局/"
                "_repr__/_eq__ 合成）+ 堆槽 unknown 源 retain/释放口径（slot_unknown）",
               "R59 B07 fix: 协程形参与 async 方法形参允许 RC 堆类型（类实例/容器：创建包装"
               "入口 retain 写帧槽、resume 出口 release_slots 释放，stage0 compile_suspendable_"
               "function 同口径；此前只收标量域把 async 方法的 Worker 形参 fail-closed）",
               "R59 m4-parity fix: lang_gaps 下 repr(用户类实例) → vcall __repr__、类实例 ==/!= "
               "→ vcall __eq__/__ne__（stage0 expr_dunder/compare_ops 口径；dataclass 合成的"
               "嵌套字段/类用法，l5_accept 5/5）",
               "R60 cov-class: 类体求值（类属性隐藏全局/字段默认值）+ 类泛型下标构造 + "
               "__slots__ 模块级语句降级；lower 组行限再切（新增 lower_base_a/lower_expr_a/"
               "lower_call_a/lower_stmt_a/lower_mod_a 尾段，保持每段 <=1200 行）",
               "R60 covasync3: 协程跨挂起 spill（spill_across_suspends 移植：dominance/"
               "liveness + 帧槽落/取 + rc_inc/rc_temp 所有权）；await 放宽到任意表达式位置；"
               "协程 statement 子集扩到 while/for-range/raise/try(无 await)/with(无 await)；"
               "新增 lower_async2.py 段（asyncio 原语 Event/Lock/Queue/Semaphore 注解/类型/"
               "rt 直调表 + 协程循环水位助手；从 lower_async 中段切出保 <=1200）",
               "R60 cov-exc2: 异常覆盖（isinstance 异常类目标 pa_is_exc、内建异常值构造、"
               "EXC_TYPE_NAMES 全表对齐 stage0 is_exception_name）",
               "R60 T-COV B04 余项: collections 容器族（Counter/defaultdict/OrderedDict 构造 + "
               "dict.most_common）+ deque 全方法/下标/迭代/list()/len/maxlen + 函数内 import 原生模块"
               "别名与 from-import 绑定（lower_native 表 + lower_natcls 接线 + lower_mod/expr/expr2/"
               "stmt/for_cls/infer/mod2/call 接入；dict unknown 洞 coerce）；canonical +5 用例",
               "R60 cov-eq: 新增 lower_op_eq.py 段（容器/dunder 相等 list/dict/tuple/set/range 的 ==/!=、"
               "__eq__/__ne__/__lt__ 等 dunder、元素链描述符；str/bytes % 格式化、str.format 最小建模；"
               "自 lower_op.py 切出保持 <=1200 行）+ lower_expr 的 % 结果类型 + lower_op_method 的 "
               "str.format 分派/返回类型",
               "R60 cov-gen2: 生成器扩展（生成器体 while/for/for-gen 循环接线经 lower_stmt/"
               "lower_for_cls；生成器方法 resume+包装双槽/vtable 指向包装；yield from 序列形态；"
               "list(gen)/next(gen)/gen.send 调用面；生成器元素类型两阶段 fn_call_rets 快照 + "
               "devirt 结果类型判据；生成器帧堆/unknown 槽释放与创建包装 is_gen_wrapper；"
               "lower_gen 行限再切新增 lower_gen2.py 段）",
               "R60 cov-set: 新增 lower_set.py 尾段（set/frozenset 容器面 + dict 方法余项：字面量/构造/注解/运算符/比较/子集谓词/迭代/print、dict copy/update/pop/popitem/fromkeys/dict(d)/dict(**kwargs)/dict(pairs)/{**a} 解包、bool()/容器真值/空 tuple 与变长 tuple 打印）；lower_expr/expr2/op/op_method/print/stmt/mod/mod2/builtin2/ir/base 接线（行限内挪移 dict_literal_ty 实现到 lower_set）",
               "R60 itertools: 新增 lower_itertools.py 段（chain/islice/repeat/product/permutations/"
               "combinations/wr/zip_longest/accumulate 的 rt 直调 + itertools.chain.from_iterable 语法"
               "特判 + NativePython 模块接线）+ print 的 Optional/空 tuple/变长 tuple/异构 tuple 字段"
               "（print_value 口径）+ 变长 tuple 下标 + seq_as_list 收 range；canonical +5 用例"
               "；R60 B04 余项: re.Match | None 的 Optional 真值（truth_val/not → pa_truth_unknown）"
               "+ 空索引判据补 pa_truth_unknown；canonical +1 用例",
               "R60 cov-loop（再 rebase fc547f73）: for 迭代源分派余项（元组目标解包 infer/gen/"
               "模块级；enumerate/zip 快路径含 dict/set 守卫与 Name 目标；range 对象/动态步长"
               "（协程帧 stop/step 槽）；enumerate/reversed 物化；dict 下标 del）；与 master "
               "B13 重叠面用本轨一般化实现（lower_builtin3 只留打字助手），lower_stmt_a 去 "
               "master 重复尾段（manifest 拼接残留修复），gen_for_range_call 移入 lower_with（行限）",
               "R60 cov-loop fix: enumerate/reversed 的空 list 字面量实参（typed literal 洞）"
               "物化与结果类型按 list[unknown] 定型（gen_enumerate_call/gen_reversed_call 用 "
               "zip_seq_lower 口径；builtin_misc_ty 的 enumerate/reversed 同上），修 "
               "builtin_enumerate canonical IR 差",
               "R61 M2: lowering -O 档位（LOWER_CFG + 三处 unchecked 标记/for 元素装载"
               "body_load_first、min/max int 列表 AVX2 归约、str_iadd 后置精化；"
               "对应 stage0 lower opt_level>=1/2 分支）",
               "R61 M2 envslot: lower_base 新增 ENV_SLOT_POOL/CELL_FLAG_POOL（ClosureMeta "
               "env/cells 口径），lower_mod2 每函数回填，经 ir_set_opt_meta 第四/五参交给 "
               "IR 框架（inline can_inline / rewrite_direct_calls 判据）",
               "R61 M2 文本口径: float_ir_text 负零（-0.0 -> \"-0\"，与 opt_float_text 同步）",
                "R61 T-COV B04: 新增 lower_native2.py 段（operator.index/length_hint/"
                "setitem/delitem 调用点特化 + os.makedirs 手工实参装配 + native 表成员"
                "统一实参绑定 mod_bind_args 的 stage0 bind_args 两遍序）；os 成员表余项"
                "（listdir/walk/fdopen/getenv/makedirs，optstr/file 类型 token）；pymod 模块"
                "函数作值；Path→str / open(Path) / AnyPathStr 的 path-like 接线",
               "R61 B01: 新增 lower_infer2.py 段（局部空容器/裸容器形参的类型洞使用点回填："
               "append/insert/extend/下标写/调用点期望/返回注解/字面量元素证据 + 多轮收敛；"
               "infer_stmt/gen_stmt 按行号回填）+ unknown 字段（object/Any 注解与 None join "
               "隐式字段，field_heap=2 注册表释放）+ store_field unknown 源类型口径",
              "物化与结果类型按 list[unknown] 定型（gen_enumerate_call/gen_reversed_call 用 "
              "zip_seq_lower 口径；builtin_misc_ty 的 enumerate/reversed 同上），修 "
              "builtin_enumerate canonical IR 差",
               "R61 T-COV B14: 方法面扩批 —— str partition/rpartition/rindex/rsplit/splitlines/"
               "translate、bytes 方法面（upper/lower/strip/replace/split/find/count/startswith/"
               "join/hex/isascii 等，新增 lower_call2 的 bytes_method_ret_ty/gen_bytes_method_call）、"
               "list/tuple index/count/remove/extend/sort/reverse（含 sort(reverse=)）、int/float "
               "is_integer/hex/as_integer_ratio/conjugate/to_bytes、生成器 close()、dict.get 单参"
               "（pa_dict_get_opt 可选返回）+ dict.setdefault（pa_dict_try_get 帧槽口）+ list(set)"
               "物化 + 空 dict 全局按 update 字面量填洞",
               "R61 T-COV B14 fix: float.hex/int.to_bytes 的 tc 类型按 stage0 unknown 口径"
               "（print 走 pa_print_any、float.hex 不 push_temp）+ 空 list 字面量作 str.join 实参"
               "（list.new{} 标 list[unknown]）",
               "R61 T-COV B15: 局部空 list 洞按 append 证据回填（lower_decl.refine_empty_locals + "
               "infer/compile 接线）+ 容器元素写入种类（pa_list_prep/append/下标写）+ bytes "
               "下标/切片/拼接 + tuple 切片 + list 字面量 bytes/None/range[int] + 裸 list "
               "形参洞的函数体调用点证据（module/函数两层扫描）；新增 lower_expr2 尾段助手",
               "R61 T-COV B15 fix: 变长 tuple 动态下标元素类型 + 空容器洞全局"
               "（空字面量来源）才可按证据细化（narrow_none_placeholder）",
               "R61 T-COV B15 fix2: 写入种类按 coerce 后 vreg 类型（int→float 例外）；"
               "dict 洞按解包源排除 + 裸 list 注解空字面量全局也计入洞",
               "R62 qdebt (docs/arch/138 Top5 前 3 项)：dyn_assign_check（Any→有标注 "
               "list[堆元素] 的 pa_dyn_check 发射：lower_expr2 助手 + lower_stmt 槽/全局接线）+ "
               "dict 字面量 unknown 元素域 retain_elem（lower_op：move_fresh→take / "
               "retain_elem(own_kind)，unknown 键/值保守 retain）+ 空 list 字面量元素洞 "
               "list[unknown]（lower_expr2）+ pymod unknown 形参 float 装箱（lower_call2 "
               "pymod_box_unknown_float_args + lower_pymod 接线）+ re.Pattern.sub 实参求值序 "
               "text→count→repl（lower_natcls）",
               "R62 M2: 新增 lower_borrow.py 段（stage0 lower/borrow.cpp 的只读借用槽"
               "细化移植：PARAM 根候选/retain store 形状/出口 release 形状逐条对齐；"
               "FRESHLOCAL/PRIVATE_GLOBAL/GLOBAL 根未移植 fail-closed）+ lower_mod2 的"
               "-O2 lowering 后置精化段调用（canonical -O0 零调用、产物逐字节不变）",
               "R62 T-COV B05（标准库/file-io 面）：新增 lower_io.py 段（bytes 字面量非 ASCII "
               "原始字节 IR 池口径 + for 文件对象迭代 + pathlib 元素迭代/变长 tuple + f-string "
               "Path/容器格式化）；lower_mod2 的 dump_ir 池项按字节 quote、pub=字节数/码点数 + "
               "模块级 for 推断（pathlib/file/变长 tuple）；lower_for_cls/lower_stmt 的 for 元素/"
               "文件对象分派；lower_base/asm_func 的 u_utf8 改 encode 字节口径；lower_call 文件"
               "readlines/写 unknown/open(fd)/unknown 路径 + list(bytes)；lower_expr/expr_a 的 "
               "list[bytes]/bytes 字面量 raw 接线；lower_op 的 f-string Convert 分派；"
               "lower_natcls 的 Path.mkdir 求值序；lower_op_method 的 int.to_bytes 缺省 const",
               "f81308c7faf63a38；R62 T-COV B12/B17: 调用点实参绑定（关键字/默认值"
               "/*args/**kwargs/Starred 展开）+ sorted(key=)/list.sort(key=) 键表 +"
               " ABI 形参元信息（abi_param_names/types/meta/fn_fty）",
               "R62 T-COV B18: coerce 全量对齐 stage0 Lowerer::coerce（数值域 Convert/"
               "unknown↔float 装箱解盒/Optional 剥壳/Path→str/非数值直通）+ lower_base "
               "尾段挪入 lower_base_a（行限）；BoolOp 全 join/装箱实现（boolop_join_ty + "
               "gen_boolop 双槽/big 分支/unknown 真值）+ lower_expr 尾段挪入 lower_expr_a；"
               "AugAssign 槽加宽（int += float → 目标槽/容器元素/类字段/全局加宽 + 全局/"
               "字段预扫 + typed literal 容器构造）+ 行限重切片（lower_stmt→lower_stmt_a、"
               "lower_ir→lower_decl、lower_op→lower_op_eq、lower_mod→lower_mod_a；"
               "typed_container_want/own_ret_ty 落 lower_infer2）",
               "R63 M4 RA: OWNED_FLAT/OWNED_OFF/lower_owned_flags（每函数基础槽的"
               "stage0 slot_owned 静态标记进程内交接）+ lower_borrow 记录借用槽，"
               "供 asm 的 -O2 帧记录 owned 清单重建",
               "R63 B02: 定宽整数（i8/i16/i32/u8/u16/u32/u64）typed literal + 算术/移位/比较/打印归一化（sup_ty/coerce/arith_ty/int_promote_ty、cast_* 内建、定宽 dict/set 注解）；新增 lower_fixed.py 段（lower 组尾）",
               "R63 T-COV B12: 新增 lower_methodargs.py 段（类方法/构造 ABI 实参绑定："
               "默认值/仅关键字/*args/**kwargs、显式未绑定 C.m(obj,...) 直调、构造包装"
               "函数类型文本 =?/*/** 标记；方法完整 ABI 形参表）；lower_expr 类预扫描接"
               "完整形参面 + 推断回灌继承查找表（lower_infer lk_* 同步/默认值形参定型/"
               "关键字与定长 tuple 展开的调用点证据）；lower_call 构造/方法调用点接"
               "meth_ctor_abi/meth_call_abi",
               "R63 B02: Optional[T] 值面分派（sup_ty/coerce/expr_type/gen_binop 的"
               " Optional 剥壳）+ `x is None`/真值窄化（narrow_optional_cmp/truth）"
               " + 模块级 assert 的全局声明类型窄化（infer_assert_narrow_glob）+ 新增"
               " lower_assert.py 段（assert 语句降级：test 判真分支 + pa_raise，"
               "parser 把 msg 存 group（AST dump 只打 test，与 stage0 ast_dump 同形）；"
               "narrow 助手与 infer_assert_narrow_glob 挪入 lower_assert.py 保持段 <=1200 行；"
               "Optional 值面分派：attribute/subscript/method 接收者/len 按内层类型 + "
               "asm 槽/字段堆位按内层类型 + typing 合成接口表（lower_assert.typing_seed；"
               "lower_pymod 的 pymod_ensure 单点挂钩保持 <=1200 行））",
               "R64 T-COV: 新增 lower_subprocess.py 段（subprocess.run 高频关键字 + "
               "CompletedProcess 属性面：PIPE/STDOUT/DEVNULL 常量表、str argv 归一化 "
               "pa_str_wrap_list、flags/modes 位打包的 call.rt pa_subprocess_run、"
               "returncode/stdout/stderr getter；lower_natcls 的 callee/attr 助手接线，"
               "natcls_ret_text 移至新段保持每段 <=1200 行）；R64 Popen 最小面"
               "（构造/pid/returncode/stdout/stderr/stdin 属性 + wait/communicate/"
               "kill/terminate/send_signal 方法；lower_stmt/lower_stmt_a 补文件对象"
               "for 迭代接线，gen_for_file 此前未挂钩）",
               "a3ff7dbb6131fa82",
               "R64 qdebt-rc: 402 早退出口 RC 记账（slot_owned 快照 + 出口补 load+dec_unknown）+ str_concat SSO set.add retain 口径 + 495 槽写点 store_slot unknown 状态机",
               "R64 runtime 补丁: deque 缺省 maxlen 0 -> INT64_MIN（stage0 import_stdlib_coll 同口径；显式 0=零容量）",
               "R65 p0exc: 异常降级对拍新运行期模型（with 异常路径 pa_exc_accept/pa_exc_done/pa_reraise；"
               "零开销 try 的 finally 走 gen_exceptional_finally 复刻：ExcAccept + rc_dec + "
               "ExcDone 清理项 + 裸重抛）",
               "R66 T-COV B03/B11: 恢复 R62 B05 丢失的两处挂钩（lower_op_eq 的 f-string "
               "Path/容器 Convert 分派、lower_stmt_a 的 container_elem_ty2）+ f-string "
               "!r/!s/!a 转换 + 纯 Python 模块 *args（heapq.merge）与函数内 from-import "
               "局部槽绑定；lower_pymod 尾段切出 lower_pymodimp.py 保 <=1200 行；"
               "*args 打包 retain 口径 = stage0 retain_elem（恒 rc_inc，非 fresh take）",
               "R66 B10: 新增 lower_comp.py 段（推导式 LC/SetComp/DictComp 表达式级降级：stage0 lower/comp.cpp 同步最小分支复刻 —— 迭代源/list/tuple/str/dict/set/range/unknown、多层 for+if、comp_slots 作用域、rc 水位/len 重读补丁；lower_expr/lower_expr_a 的 LC/SCGE/DCMP 分派与 desugar 合成 Call 放行；列表字面量 * 展开；for 目标槽 store_slot 所有权）",
               "R67 B02: 注解形态扩展 —— sup_ty_extra（unknown/range 签名面）+ "
               "ann_sub_extra（deque[...] 元素擦除）+ coerce str->big + unknown 一元负"
               "（pa_any_neg）+ 裸 list[unknown] typed literal 的 float 装盒"
               "（pa_any_from_f64）+ 显式 list[object] 的空字面量洞不细化"
               "（corpus accepted 394->404）",
               "R68 T-COV B05: 多继承段（新增 lower_inherit.py：自 lower_expr.py 切出"
               " dataclass 展开段 + 多基类解析/MRO/布局基类/字段前缀/vtable 合并；"
               "lower_base 的 Cls 多继承字段与 cls_build_lk MRO 合并；lower_mod_a 的"
               "MRO vtable 合并；asm/asm_func 的 MRO 祖先判据）",
               "R68 qdebt: IR 逐字节 +5 —— typed list literal 的 unknown 源 retain 走"
               "注册表（pa_rc_inc_unknown）+ 形参序言/入口 mark 行注记 = 函数定义行 +"
               " bytes + bytes 走通用 Bin（bin.add；不是 pa_bytes_concat）+"
               " sorted/list.sort(key=) 的 reverse 用 ~kind 编码（不再 pa_list_reverse；"
               "lower_mod/lower_call/lower_op/lower_op_method）",
               "Lower 返回独立 IrMod，文本和内存交接由调用者从同一结果生成。",
               "R68 M4 元数据交接: lower 侧 slot_unknown 池（循环目标升级历史位、"
               "inline 追加槽 owned/unk 消费）+ 每函数基础 vreg maybe-pointer 位池"
               "（幽灵 vreg 的临时区扫描位图）；lower_stmt store_slot 补 stage0 的"
               "slot_unknown 置位（升级/unknown 槽分支）；lower_mod2 尾调"
               "lower_meta_pools_fill（-O0 产物逐字节不变，M4 559->563）",
               "R69 qdebt: IR 逐字节 332->339（+7）/asm +3 —— 401 needs_dynamic_big"
               "模块级标志（dynbig_scan）+ dict 未知键写 retain_elem 注册表口径 +"
               " devirt_module 移植（Global/FuncAddr：329/dynamic_print_values/"
               "stable_reverse_keys）+ unknown 基座下标 pa_any_index（list_sort_key/"
               "zip_star_unpack）+ *args load.slot 表达式类型 tuple[T, ...]"
               "（star_args_forward）",
               "R69 T-COV B02: unknown 值域值面 —— sup_ty 联合签名面 + ann_union_join（数值塔折叠）+ isinstance 静态折叠/类目标运行期探针 + isinstance 流敏感窄化（narrow_isinstance）+ walrus（NamedExpr/gen_namedexpr）+ unknown 接收者属性读（pa_dyn_get_attr）+ coerce/print/own_kind/store_global 的联合域归类 + dict[float] 键注解/字面量；入口签名面既有 IR 逐字节口径不变（canonical 572/572）",
               "R70 M4 vreg_nonneg 交接：IrFn.vnn（fn_def/alloc 维护）+ lower_base_a NN 池（lower_meta_pools_fill）+ lower_nn_of_body（stage0 nonneg_of 文本面复刻）；-O0 产物逐字节不变，M4 566->567",
               "R70 B22: del 下标/切片删除 + 切片赋值（lower_stmt.py 的 del_target_name/"
               "gen_delete 移入 lower_stmt_z.py 保行限；del/gen_assign_to 新增 list 下标/"
               "切片分支，pa_list_del_index/pa_list_slice_del/pa_list_slice_assign）",
               "R70 qdebt 262: 拆 ABI-ret/call-ret 两表 —— 未注解且函数体无 return 语句时"
               "FuncInfo.ret=null：IRFunction.ret（ABI）=unknown、类型文本/调用点类型=None"
               "（IrMod.fn_ret_null 标记 + infer_returns_mod/gen_finalize_y/fn_fty 三处口径）；"
               "另：inc_params 的 unknown 域判定纳入显式联合（TyKind::Unknown）；"
               "262 IR+asm 逐字节、corpus IR 341->342",
               "R71 qdebt: 联合类型族逐字节（narrow_walrus_isinstance/isinstance_neg_branch/"
               "571_union_types）+ del_method：形参联合域入口 load 类型/出口 release、"
               "联合全局 IR 声明类型归一 unknown（finalize_globals 移入 lower_borrow）、"
               "合成 ctor 泄漏 EarlyReleaseSite 复刻、store_field retain_for_store 口径；"
               "lower_ir/lower_mod2 行限回收（1201/1211 -> 1197/1196）",
              "262 IR+asm 逐字节、corpus IR 341->342",
               "R71 B06: 类对象值模型 —— need_class_obj（类名值位置 cls_val_used）、"
               "class 装饰器应用（gen_class_decos/__pyadamas$classdeco$）、ClassObj 值面"
               "（type[C] 槽/全局签名、__name__→pa_class_name_any、print/str/repr→"
               "pa_class_repr、类值构造、类目标 isinstance/issubclass 折叠；"
               "lower_call 尾段切至 lower_call_a 保 <=1200 行）；accepted 423->425",
               "R71 T-SPEED: lower 期线性查找缓存（gfind/intern_str/cls_find 名字->下标（带下标/名字校验，跨模块安全）；vs 的 %N 文本缓存；is_exc_name 改集合查表）。L5 自编译同窗口 A/B（2 轮交错 min）：同输入 65,037.5->57,971.9 ms（-7.07s/-10.9%），生产形态 -6.12s/-9.41%；同输入产物 .s 逐字节相同",
               "R71 T-SPEED: Env.find 查表缓存（lower_ir.py 仅 Env 类：idx dict + 下标/名字校验，set 新名同步；行数 1188->1194）。同输入 A/B（2 轮 min）：57,593.5->56,667.9 ms（-0.93s/-1.6%；r1 -1.61s）；同输入 .s 逐字节相同",
               "运行时审计：迭代参数检查、零次 product、deque 显式上限、生成器 send 标志与异常变长 args",
               "type_tags：语言特性强制开启，否则读取显式覆盖或按源码按需启用；"
               "结果由当前模块的 LoweringFacts 交接，"
               "isinstance 的 unknown 值域内建目标在 type_tags 档改发运行期"
               "pa_any_type_is(v, tag, code)（lower_op.tt_type_code）；契约档"
               "（TYPE_TAGS=0）产物逐字节不变",
               "R73 P0 mixed: 模块级空 dict 洞细化后重跑 for-target 全局退化"
               "（lower_mod.for_fix_after_refine + lower_mod2.setup_globals 接线；"
               "stage0 是「先回填洞、后 hoist_globals」，此前顺序相反导致循环变量"
               "全局停在旧具体类型 -> inline_dict_smoke SIGSEGV）",
               "R73 P0 lowering_divergence：for 目标重绑定下显式标注/形参声明类型保持（Env.ann + FOR_HOLE_NAMES + for_target 三处 pin；模块级重复赋值/异构 list 字面量 join 退化 unknown；"
               "list 字面量 float 与异构元素 join 退化 unknown；list[unknown] 的 in 双重装箱修复）",
               "R73 模块编译链：新增 lower_modmode.py 段（被导入模块的 lower 分支："
               "__pa_init/None、__name__=模块名、lang_gaps 门控只入口、出口清理分派、"
               "顶层作用域判定 mod_is_toplevel_label）；lower_mod2 顶层函数入口走 mod_* "
               "助手；lower_base/lower_op 类限定名/类 id 用模块运行时名；"
               "入口单文件口径 IR 逐字节不变",
               "R73 cov-b13: 内建面扩展（id()/tuple()/hash()/any()/all()/sum 2 参与 tuple·big·定宽/"
               "type(x) 非异常/repr+str(tuple)/sorted(str,unknown)/min·max(big)/abs(big)/format(big)）；"
               "新增扩展实现于 lower_builtin3 段尾、sorted 物化助手于 lower_with 段尾（新顶层名，"
               "基线名保持原序）；线限切段后 rebuilt sha 更新",
               "R73 T-COV B07/B08: 生成器 return/raise/try 检测与任意屈服位置 + 协程堆返回"
               "（ret_slot 走 store_slot 所有权）+ 挂起点 handler 快照（suspend/rearm/close 块）"
               "+ sig_heap_ok 签名面 + 模块异常别名 except；153_traceback/"
               "fd_wait_invalid_range/568_asyncio_timeout_error IR+asm 逐字节",
               "R73 cov-m1: lower_decl_a.py（类属性读/存降级尾段）与 lower_call_b.py（repr/str(tuple) 助手 + 构造降级头段）切出；B17/B13/B12 扩展",
               "R74 P0-a: 类装饰器类对象绑定顺序（classdeco 全局先绑类对象、装饰器链结果存 class 全局；139/class_decorator_name 输出==C++）+ 局部容器洞显式 list[object]/Any/unknown 元素不按使用点证据细化（下推 infer2 候选排除 + 切片赋值元素证据取右值元素类型；204/188/487/list_self_ref_rc/inline_dict_smoke 输出==C++，204 IR+asm 逐字节）+ canonical 572/572 不变",
               "R74 P0 with: FileClose landing pad 改为 stage0 口径（pa_file_close 后直接"
               " pa_exc_reraise + unreachable；删去套的 suppress branch/pa_reraise，"
               "修 506_file_io with 异常路径 No active exception to reraise）；"
               "R74 P0 263: gen_list_typed_literal 的 float→unknown 装盒元素在装盒后"
               " rty 记 unknown（fresh 盒由容器 rc_temp_take 转移所有权；此前漏 take"
               " 导致临时栈+容器双释放）；"
               "R74 P0 283: 普通赋值下标写目标的容器元素槽加宽（sub_assign_widen +"
               " inf_collect_locals 同口径；c[1]=0.5 使 list[int]→list[float]）；"
               "R74 P0 deep_nest: 模块级全局重复赋值的 join 按 stage0 declare 口径"
               "（None/unknown → 新类型；容器族冲突/容器 vs 非容器 → unknown），"
               "mod_assign_join/container_family 从 lower_op_method 尾段挪入 lower_set"
               "（1200 行硬限）；dict 字面量值域放开 unknown（dict[str, unknown]"
               " val_own=2 的写点注册表 retain）；None 赋值按 stage0 assigning_none"
               " 保持已有类型（修 72_sorted_key tuple 全局被误退化成 unknown）",
               "R74 T-COV: list[big]/range/bytes contains + file 方法余项 + list[unknown].insert\n"
               "+ unknown->big/big->定宽 + u64 混合比较 + big set 字面量 + ifexp unknown join\n"
               "+ 容器元素级加宽 promote_container（list/set→big）+ sum big/定宽槽所有权修复；\n"
               "accepted 458->466、IR 逐字节 372->374、asm 360->363（全量零回退）；\n"
               "线限再切：lower_base/lower_op/lower_op_method/lower_call 尾段挪入后继段",
              "R73 cov-m1: lower_decl_a.py（类属性读/存降级尾段）与 lower_call_b.py（repr/str(tuple) 助手 + 构造降级头段）切出；B17/B13/B12 扩展",
               "R74 p0-c: lower_builtin3 聚合归约（sum/any/all）临时槽所有权口径修正——"
               "堆槽 store 改走 store_tmp_slot（fresh 值 rc_temp_take；不 take 时语句水位"
               "残留导致出口 fn_mark cleanup 与槽释放双 dec，sum([], 0.5)/any([]) rc139）；"
               "sum/any/all 的空 list 字面量实参按 typed literal list[unknown] 定型；"
               "lower_base_a 补 coerce 的 tuple 元素级转换（tuple_convert：定长同元数、元素"
               "类型不同的逐元素 index.get.unchecked+coerce+tuple.new，修复 406）；"
               "小分支修正：lower_infer2 列表洞证据只回填**裸容器注解**（显式 list[T]/"
               "list[object] 锁定不再被 append 证据改写——自环 list RC 崩；lower_stmt "
               "infer_join 的 None 弱类型重定型（rv=None 后 rv=s 槽/expr 变 str，261）；"
               "lower_assert ann_union_join 的 X|None 保 Optional（big|None 等不再被数值塔吞）；"
               "lower_print gen_print_val 补 big 内层打印（Optional[big] 的 some 分支）；"
               "lower_stmt 的 None 弱类型重定型收窄到变量重绑定（仅 infer_targets，"
               "不污染 chain/unpack 的通用 join）",
              "R73 cov-m1: lower_decl_a.py（类属性读/存降级尾段）与 lower_call_b.py（repr/str(tuple) 助手 + 构造降级头段）切出；B17/B13/B12 扩展",
               "R75 realign-misc: weakref 底层原语移植（_weakref_new 1/2 实参、_weakref_get/_weakref_count 在 lower_builtin3 段尾降级 + 静态类型；gen_finish 的 unknown 完成值 rc_inc_unknown 交接，stage0 src/lower/gen.cpp 同口径）",
               "R75 realign-exc: 新增 lower_exc.py 段（stage0 lower/exc.cpp 异常展开重写移植：collect_zero_cost_tries 形状判定 + lower_try 分派 + lower_except_dispatch + lower_finally 双变体 + lower_try_zero_cost）；lower_raise/lower_stmt2 的 raise 重写与 emit_cleanup_exits 新口径；删除 early_fin_blocks/relocate_early_fin；lower_mod 异常段移出",
               "R75 M2: 新增 lower_listsuffix.py 段（stage0 lower/list_suffix.cpp 的 B2"
               " 唯一持有者 list 后缀原地收缩精化移植，-O2 lowering 后置；canonical"
               " 零调用）+ lower_fill.py 追加 for 形态切片拷贝惯用法"
               "（lower_copy_range_idiom）+ delete_ops.cpp 的 clear_slot unknown/借用槽"
               "释放口径；线限切段后 rebuilt sha 更新",
               "R74 modules2: 8 个新段切分（lower_ir_a/native_a/pymod_a/op_a/op_method_a/call_c/builtin2_a/promote）+ 模块链余项",
               "R75: 保持显式 object/Any 槽动态类型、C3 线性化与沿实例动态 MRO 查找的 super 调用",
               "R76: 返回注解嵌套洞、变长元组与跨模块标签模式",
               "R77: 受限 .cpya 接口解析与外部调用、bytes(n)、文件方法与动态选项校验；lower_call 切段",
               "R78: 类工厂和构造绑定、动态容器所有权、JSON、异常信息与文件定向打印",
               "R79: 虚拟线程、匹配、类运算符、反射、嵌套生成器及容器推断",
               "R80: 异步迭代与清理、任务回调、动态方法和字段、装箱与数值域",
               "R81: 异步推导式共享迭代与挂起协议、合成生成器作用域和实参定型",
               "R82: 绑定值、参数展开、导入签名、继承类型与异步迭代布局",
               "R83: 导入模块保留全局间接调用，类体裸字符串不移动到模块顶层",
               "R84: 导入类按需注册、保留虚调用和装饰器引用",
               "R85: 成员判断、复数提升、字节与范围迭代、可调用列表及随机打乱",
               "R86: 显式 Python 桥接、类型化容器、闭包共享、类方法与可调用值",
               "R87: 局部类布局、类方法和属性、回调参数、整数提升及原生记录",
               "R88: 枚举、日期、生成器消费、比较链、C 绑定与属性协议",
               "R89: 生成器委托与捕获、方法绑定、结构体、类型收窄和原生调用",
               "447992b06cc7e9ae",
               "R89 全覆盖：布局与回调、装饰器、模块类、闭包与异常",
               "741269fe97aac51d",
               "R90: 按模块维护函数首项与重名计数索引",
               "5e2a0a45e8db9ca3",
               "R92: 作用域快照、全局与类索引、模块表和哈希扫描",
               "34b612d57deac675",
               "R93: 按候选启动推断、联合类型切片及返回检查",
               "0a2f513a59dc07dc",
               "R96: 独立函数及类方法预降级、范围收尾与参数证据剪枝",
               "d157bac9998a52d5",
               "R100: 按编译模块重置挂起的引用释放记录",
               "02b345f910f05f96",
              "R104: 统一标量比较契约，目标层按语义选择条件码",
              "7d9113d12908d002",
              "R105: 显式构建上下文、文件级交接与依赖 ABI 隔离",
              "f2e85a90fdf4b80b",
              "R106: 降级结果持有类布局、导入与函数帧事实",
              "7b324de22bc99838",
              "R107: 模块级目标类型、ABI 标记与共享表示规则",
              "5b63692b83751ef8",
              "R108: 模块身份、输出计划与发射游标隔离",
              "c98edd5649d2abf7",
              "R110: 闭合接收者类型和连续乘加区间快路径",
              "8176c0a8d1b5d8c8",
              "R114: 受限前向类型、循环读布局与整数值复用",
              "d81d2b73a9ed42fd",
              "R121: 打印实参先求值、保活与星号快照",
              "06deb56d70ff4f27",
              "R123: 按注解目标构造动态字典并在写入前完成浮点装箱",
              "f1584061cf5cec52",
              "R130: 普通函数局部读取绑定检查及异常目标清理",
              "72dcfd0f651dcb3b",
              "R131: 闭包空 cell、自由变量异常、nonlocal 删除及捕获的异常目标",
              "3c0247b80ed0f70e",
              "R132: 挂起帧绑定检查、异常注入与关闭路径、嵌套协程",
              "cd8f259f4e67908e",
              "R133: finally 词法跳转、退出抑制、异步重抛及异常链",
              "28e053e0120bdfc8",
              "R134: 跨求值借用保活、实参释放和临时接收者",
              "c86f49f3c40ce769",
              "R135: 增量目标单次求值、隐式协议保活与星号实参绑定",
              "b8ca55a8202ff41e",
              "R136: 定义时默认值、参数展开与关键字冲突处理",
              "b6afba5aa07f41ff",
              "R137: 闭包实例默认值、间接调用与异构转发",
              "48b8d92f1df0214b",
              "R138: 多出口默认参数、间接接收者与挂起闭包",
              "189065e4d7684903",
              "R139: 浮点商余、零除与增量转换",
              "dc19f340b9c6657a",
              "R140: 动态极值、整数键与大整数列表",
              "f3bd333d5f903cec",
              "R141: 内建迭代帧、默认值与委托恢复",
              "45f3e1272e65aad1",
              "R142: 迭代默认值跨槽保留零和布尔身份",
              "8befe2f1ada259cc",
              "R143: 自定义迭代默认值与重入保护",
              "7fab112e1aafa094",
              "R145: 闭包解包后传递环境，静态标量接收点解盒",
              "959dc3135b72bcbe",
              "R145: 动态容器下标解盒与数值键哈希统一",
              "be857d9ceccf1865",
              "R145: 显式槽接收、bool盒数值与打印统一",
              "00d5342c20ff6f4a",
              "R145: 闭包cell显式注解与捕获传播",
              "8dcca6a0e63bc708",
              "R145: 生成器与协程捕获注解传播",
              "7f135b9e56089e10",
              "R145: Win64 LLP64 与异常模式开关",
              "132ddcbdb87c3417",
              "R145: Win64 目标下 os/sys 平台常量按目标切换",
              "d17a6090a31297e4",
              "R145: Win64 下 pymod_dirname 与 cimport 兼容反斜杠路径",
              "2b5528e0b77fe331",
              "R146: 拆分赋值与打印、统一注解扫描和子闭包记录",
              "dea332608b06b764",
              "R146: 大整数二元运算按表选择运行库入口",
              "11e84b2120f9b58d",
              "R146: 模块注解索引、闭包记录和生成器挂起分析",
              "a3aa8018e593b94c",
              "R146: 布尔谓词、节点访问器、容器形状和模块推断状态",
              "29793fcf3ae7e505",
              "R146 P2: 生成器、容器推断和异步调用按职责组织",
              "7bc396e8e6fb338a",
              "R146: AST 审核局部布尔标记和稳定长度循环",
              "858cda304218022f",
              "R146: 直接遍历、前后缀判断及布尔返回简化",
              "b3d1879a4f4c0444",
              "R146: 简化容器和字符串条件",
              "d435d33d30bc5fb4",
              "R146: 短路分支直接退出，禁止将旧值当作未执行操作数判真",
              "59a8fe68a0393bcf",
              "R146: 直接比较标量以消除反向判断",
              "b018e7f950a4bb4d",
              "R146: 按函数保存异常清理记录与挂起快照",
              "75b0c5862e78691b",
              "R146: 合并 yield from 的恢复块、异常槽和子生成器槽",
              "ae5fdac2f4511ab5",
              "R146: 函数推断和方法别名标记使用具名记录",
              "74fc0f952e84d236",
              "R146: 函数签名和调用点类型快照归入 FunctionInfo",
              "df3ad764f1aee66d",
              "Parse nested container arguments and scope match cursor and bindings locally",
              "注释整理：移除轮次标签并修正旧 C++ 引用",
              "5ace0071e4908d66",
              "lower MATCH 遍历补齐（含空 label case 体）",
              "fe39192d49873cfd",
              "Win64 cleanup: 注册 os._disk_usage 原生函数（GetDiskFreeSpaceExW/statvfs）",
              "afacae5fb0f451f1",
              "动态域 None/bool 规范单例盒：unknown 域装箱/解盒、比较与身份、默认值补全、生成器/asend 与 open 动态选项",
              "Win64 legacy setjmp try 也检查静态非法调用（call_binding_errors.py）",
              "a25327443e789560",
              "隔离导入作用域、按函数值绑定默认参数，统一异常和类依赖、线程捕获与动态容器转换",
              "5ed5bb7888a1cde0",
              "补齐标准库合成成员、定宽常量，验证父类先于派生类，恢复规范生成器与转换表示",
              "c1807ae1ffd4b3d6",
              "按控制流选择模块成员，共享局部导入槽，普通局部名遮蔽与回调转存传播",
              "c0f70c6809dde2d5",
              "模块接口与词法绑定改用记录，解析结果和注解栈不再共享平行数组，统一原生成员及输出策略",
              "6052d6657391a4e6",
              "模块类、方法、字段与枚举迁移到类型记录，按模块独立预留方法槽，调用直接使用声明类和完整签名",
              "13192b73982683f9",
              "原生模块、构造器与函数导入共用词法绑定，删除快照和全局临时解析结果",
              "0a7c0e9d84596a2a",
              "闭包捕获与函数包装记录、单元显式导入上下文、限定用户类身份与跨边界回调默认值",
              "7aec691745bbf342",
              "独立语法访问、构造器、所有权、并行恢复和挂起寄存器分配",
              "574d0892bb4f0b73",
              "模块级清理与推断状态、类型驻留、语义分析及函数签名交接",
              "1bd9bc8a17a545f0",
              "推导式、模式匹配使用语义作用域；挂起点记录归函数",
              "40444777423fef7d",
              "回调结果未定时仍保留合法函数类型，拒绝非函数值",
              "10df2998f84f2915",
              "导入枚举绑定保留名义类型，分析入口显式接收发射策略和配置",
              "16d12b24c97e6c1c",
              "结构体布局和 C 声明归当前语义模型；语言标签归模块，抽象方法归类，元组查询改用驻留类型",
              "cfbe0b7079aabc7f",
              "移除共享类表、方法槽和结果池；查询通过模块语义与捕获事实传递",
              "172f9eb7097cceab",
              "新增函数体语义计划；局部类型、捕获与方法签名分析先于 IR，统一运行期槽分配",
              "a02f6a789bac96b1",
              "函数体计划保留返回类型快照，与方法计划采用相同交接结构",
              "466eda5d8a95cf2a",
              "函数声明的全局变量在语义阶段发布，后续函数不依赖已发射的代码",
              "fa55663a9a55618d",
              "结构化指令构造及槽、控制流、借用、去虚化查询",
              "dd274e898c3cee04",
              "退役字符串构造器与溢出扫描；常规、合成和挂起记录均使用结构化操作数",
              "f7c401673e3961f8",
              "清理挂起帧注释并核对状态边",
              "44024baff47ede20",
              "帧推断使用结构化写槽引用",
              "60b68cb2a791304c",
              "Runtime ABI: shared arity, control flow and canonical cleanup tails",
              "500506c95c7c917a",
              "Implicit field inference distinguishes list slices and scalar indices",
              "4231dc226d355027",
              "P16: share subscript and binary expression type decisions",
              "5a58e16e43368222",
              "P20/P21: unify numeric lookup and yield boxing, own indirect returns and support anext defaults",
              "7023c43bd53dff4a",
              "P21: register async iteration results after handler cleanup",
              "ae4e96d6b760ce5d",
              "P22 escape: ClassLayout.plain_base_free + lower prescan source evidence and LoweringFacts.plain_class_fields proof (single trivial __init__, scalar fields, no bases/keywords/decorators/dataclass/methods); IR metadata handoff",
              "6fc3b4d11b86daa7",
              "P35: dynamic object/unknown -> static numeric/str Optional boundary diagnostics and container tagged-None guard (rt_any/base_a)",
              "2d07d1f4e8501ace",
              "Stdlib batch1: bytes count/index bounds + bytes(-1); classic iterator list/tuple materialization and chain guard; module __package__/__spec__ metadata",
              "01008598739cd627",
              "P35 异常/异步/可选资源安全、标准库 bytes/traceback/迭代修复及 2A decode/encode/bytes 参数绑定与编码编解码严格语义（b05_raw_str 经 object 槽直通保留原始字节）",
              "195d2b0636d3c08c",
              "模块元数据（__package__/__spec__ 全局与 __file__ 绝对路径）由 EmissionPolicy.module_metadata 契约门控：__file__ 绝对路径在运行期经 pa_os_path_abspath 归一化（不烧编译期绝对路径进常量，保证三代固定点路径可复现）；canonical 规范序列化保持 R89 全局表、常量与初始化 IR 形状；coerce 的非 Optional unknown 数值转换保持原有直通口径（仅真 Optional 目标走数值/字符串可空解码），避免误伤动态容器键与无注解待宽化槽",
              "188c808994186b1a",
              "Stdlib batch2: classic __iter__/__next__ iterator consumption for set/frozenset/sorted/sum/min/max/zip/enumerate/dict(pairs)/dict.fromkeys/functools.reduce and list/set/dict comprehensions (plus desugared map/filter); reversed without __reversed__ kept fail-closed",
              "3db1a8560e5cd5a3",
              "标准库长尾第三批（os/subprocess）：os.environ 下标写回与增强赋值/del 拦截、关键字参数表、isabs/commonprefix/umask/walk/listdir/altsep 表项与成员解析，subprocess poll/input/env/wait/communicate 位置参、from subprocess 异常与 run/Popen 导入及限定异常捕获；os.environ from-import 显式拒绝",
              "8b3e272ce9226b44",
              "显式类型标注声明/重赋值/返回/参数/字段/list 边界新增 bad_decl_cross 预校验拒编静默错值（含 cls_field_annotated 支持 self.x: T 注解）；refine_gelem 补 gi<0 越界守卫；print sep/end 类型检查移出 file 条件",
              "810ce93634b24bd1",
              "os.environ 写回方法 pop/update 真写回进程环境、clear/popitem/setdefault 与别名赋值显式拒编；Path.parents 属性与 list[pathlib.Path] 下标元素类型回退",
              "f591b42a1e6ea55a",
              "声明容器元素检查与显式动态形参保留、字典构造与解包、星号缺省分支、动态列表读取和 pop 所有权分档",
              "c8606d035216460b",
              "已标注的实例字段保留声明类型，重赋值只在实际降级时检查，不在布局扫描中重复推断",
              "c4e7814e9d64c5d9",
              "列表实参统一检查与提升，导入签名保留动态列表信息；嵌套别名与切片、extend 批量写入预检",
              "5f11a49fb10c78ea",
              "字典批量写入统一键值判定、整数到浮点提升及动态装箱；update 关键字先暂存再合并",
              "67f2172b83b2b327",
              "集合哈希域统一、元组动态下标和解包长度、字典默认值及推导式表示",
              "2a2bdbaeb6771819",
              "嵌套元组隔离外层列表注解，规范序列化保留空集严格 join",
              "e126a0ca17a7acf0",
              "异步生成器通过异常恢复执行可挂起的关闭清理，引用归零保留同步重放",
              "4ea00b2163f99287",
              "异构元组迭代按位置装箱，动态集合暂存转换，跨模块字典数值提升",
              "8d48ce27cca8c726",
              "异构元组迭代与动态装箱、嵌套容器调用证据、可空异常字符串",
              "12ecae9c70e15b99",
              "动态属性协议与 object 反射、严格 zip、嵌套容器表示冲突拒编与赋值提升",
              "fce5a0fb4dd093da",
              "zip()/zip(x) 参数形态与严格关键字求值顺序",
              "df6e0de0b0308d81",
              "嵌套 list/dict 容器递归提升、元组元素嵌套检测及字面量转换",
              "945bb4834df14dd5",
              "正常构建统一类动态属性槽与字段类型位；优化器 plain 类判定保持原文证据",
              "997c56dd1515e553",
              "目标函数入口对无签名动态调用校验 list 元素表示；方法默认参数哨兵放行；canonical 序列化路径不注入诊断",
              "818d1da8010bf895",
              "模块成员表建模模块级常量与包重导出类；返回类型不静默收敛 int/float；声明槽赋值按 coerce 后类型记账；*args 星号转发与类实例 slice 参数支持",
              "4b357ef83925a299",
              "ifexp 空容器洞统一与位置诊断；type() 动态类型名；slice() 构造与类实例切片；值位置类型别名文本；@/__matmul__ 分发",
              "eeb0ea48f0eb65a3",
              "slice isinstance 静态命中与 type(x) 比较动态名回退",
              "af1c466fb1955e15",
              "ifexp 推断阶段失败记录 policy.fail_line 供诊断定位",
              "587c7267d0c4d7ac",
              "修复实例切片赋值、重导出类构造、跨模块二元运算符右参转换、未标注方法返回推断、属性类 isinstance 窄化与跨模块元组装箱",
              "e00d9bbfa168f714",
              "Optional[int] 改用永生 pa_dyn_none() 单例盒区分 None 与整数 0",
              "f970b280510e9f75",
              "zip_longest 默认 None 填充与 C 指针字段/返回值 FFI 边界包装 pa_dyn_none()；规范序列化保留 R89 旧 Optional[int] 形状；注释同步 Optional[int] 与指针边界现状；slice 字段改为 Optional[int]（#16）",
              "混合返回的固定 tuple 进入 unknown 域按元素装箱；用户绑定遮蔽同名内建调用；函数值形参签名刷新与局部函数值优先",
              "a0c2fd9ea6ee26dd"),
    # gateway：asm_emit.py 增补 native 模块成员调用的 SysV 编组与 math.sqrt
    # 内联 fast path（IR/asm 逐字节契约）。
    # pymod：asm_parse/asm_analysis/asm_emit/asm_func/asm.py 增补 import.module
    # 发射、extern 全局符号（mangle 模块前缀）、函数值间接调用（含栈实参）与
    # unknown-index 判定（全局类型含 unknown）。
    "asm": ("R45 gateway + R46 pymod: import.module/extern 全局/间接调用发射；"
            "R48 modclass: 模块类 ctor extern 全局符号（pyadamas$…$n$Cls 原样）与"
            "vcall 出参区估算（stage0 outgoing_bytes）；"
            "R48 P0: dunder 槽表/pa_has_del_classes + wide-pow2 常数除数 + list[unknown] elem_kind；"
            "R49 ilv: index.set.unchecked 解析/分发/裸 store 快路径（gen_index_set_unchecked）；"
            "R49 P0: mov 指令（同一性比较 as_bits 的机器字拷贝）parse/emit + pa_list_fill 通用 ABI 调用；"
            "R49 modclass3: pa_print_flush/pa_str_any/pa_repr_any/dict 打印 rt 注册 + module_has_unknown_vreg 补 stage0 registry_rtfn 子集；"
            "R50 with1: list.new 有元素时未定型 kind 3→2（list_kind_filled 口径）+ pa_exc_type_name/"
            "pa_exc_message rt 注册（with landing pad 的 __exit__ 实参）；"
            "R50 setjmp1: setjmp 指令解析/发射（_setjmp+movslq）、handler/raise_args/any_arith/any_cmp rt 名、handler-hazard 槽提升排除；"
            "R51 tag1: P3 shadow tag ABI 建模（unknown vreg/槽 tag 字分配 + 帧布局/prologue 清零、"
            "unknown 全局 $t 平行字与 Raw 列 0 tag store、LoadGlobal/StoreSlot/Mov/const tag 搬运、"
            "pa_any_arith_t/pa_any_cmp_t 等 tag 变体、unknown RC 三入口 tag 判别内联、"
            "零开销 try 置 has_handlers、unknown 槽不提升/常量不折叠/不融合），"
            "tag 助手函数归入 asm_sort.py 段（保持每段 <=1200 行）；"
            "R52 cover1: pa_gen_next_opt/pa_any_iter_list 普通 ABI 调用注册；"
            "NO_RA=1 频次路径下 unknown 槽参与提升（stage0 同口径）",
            "R55 cover2: 类继承 MRO 链发射/自有字段名表偏移基/named 槽 flags 与 float dyn 入口包装器"
            "（pa_any_to_f64/pa_any_from_f64）/pa_exc_register rt 注册；"
            "R56 covmod: pa_str_repeat/pa_bytes_repeat/pa_bytes_concat/pa_list_repeat/pa_list_extend/"
            "pa_list_inplace_repeat/pa_dict_copy/pa_dict_update/pa_dict_get_or/pa_range_* 等 rt 注册；"
            "R56 covunk: pa_list_sum_f64/pa_round_i64/pa_big_round/pa_big_pow_mod 等 rt 注册；"
            "R56 T-COV-2: func.code 解析/发射（恒取 shim，stage0 closure_needs_shim）、"
            "堆闭包函数 env 槽推断（mark_env_funcs 移入 asm_sort.py）与入口 %r10 落槽、"

            "pa_closure_new 普通 ABI 注册",
            "pa_closure_new 普通 ABI 注册；"
            "R57 T-COV: pa_dict_items 普通 ABI 注册（dict.items() 物化）；tuple_owner_kind"
            "对 tuple[float,...] 保持 0（stage0 list_kind 只给 List 打 4）；"
            "covmisc1: 原生模块类 rt 入口（pa_date_new/pa_datetime_*/pa_timedelta_*/pa_path_*/"
            "pa_re_*）普通 ABI 注册 + pa_re_subn_str 的 i4 实参截断（stage0 gen_rt_args_n 口径）；"
            "R58 T-COV（B13）: pa_zip2_list/pa_zip_star/pa_minmax_by_keys/pa_int_from_bytes/"
            "pa_float_fromhex/pa_bytes_fromhex rt 注册、bytes 字面量不参与 cmp_strconst 立即数"
            "特化、内联元组快路径在存活堆索引模式下走 pa_tuple_inline_finish 补登记",
            "R58 covexcept: pa_exc_value_args/cause/type_name、pa_raise_instance/pa_exc_accept_instance、pa_exc_value_new_args rt 注册；unknown-index registry 判据；asm 尾段挪移（行限）",
            "R59 T-COV B08: asm_emit.block_terminated 增补 gen.yield（resume 挂起终止指令，"
            "与 gen.await/gen.rethrow/gen.done 同口径）",
             "R59 B07 async: asyncio 模块成员表/Task·Future 方法集的 rt 注册（pa_asyncio_gather/create_task/wait_fd/pa_asyncio_task_done 等普通 ABI）+ pa_queue_new i1 实参截断 + pa_timeout_new(f1)/pa_asyncio_wait_for(i1f1) 浮点编组（gen_async_special_rt 移入 asm_func.py 尾，保持段 <=1200）",
            "R59 T-COV cov-unk: pa_any_len/pa_list_index/pa_list_contains/pa_any_contains rt 注册、pa_any_from_f64 的 GenRtF1 编组、IR 形参切分按括号深度（函数值形参）、rt_raw_ret 移入 asm_func 段",
             "R59 m4-parity: P2（type_tags）发射（序言 ptag 侧信道清零、直调 tag 数组、"
             "lang_gaps debug_name 重建、dataclass 合成方法进类元数据）",
             "R59 B07 fix: gcrel 两阶段释放（异常上下文槽种类 3/4 在 status 检查前无条件"
             "释放，RC 槽 1/2 仅在 status!=1 时释放；stage0 codegen.cpp 口径）+ gen_list_new "
             "的 MakeList imm 还原（IR 不打印 imm；list[unknown] 全堆同型元素还原 1，"
             "asyncio.gather 实参列表 stage0 显式置 imm=1）",
             "R60 T-SPEED（emit 相优化，行为/产物逐字节不变）：活跃性分析 32 位字位图"
             "（asm_analysis analyze_func）+ 逐函数 mop 文本缓存（build_mop_cache）；"
             "块内 alias/cv 状态改世代戳惰性失效（asm_func emit_block、asm_parse_meta "
             "EmitState）、块内首用/槽 store 点按需扫描（slot_alias_ok）；%fs TLS 符号"
             "常量（rt_tls → TLS_*）；产物对 canonical 513 + L5 自编译逐字节一致",
             "R60 covasync3: asyncio 原语实例方法 rt 注册（pa_event_set/is_set/wait、"
             "pa_lock_acquire/release/locked、pa_sem_acquire/release/locked、pa_queue_"
             "put/get/qsize/empty/full/join/task_done/put_nowait/get_nowait）",
             "R60 cov-exc2: pa_is_exc rt 注册（异常类 isinstance 目标）+ unknown-index "
             "registry 白名单补 pa_is_exc（stage0 rtfn registry 口径）",
             "R60 T-COV B04 余项: deque/collections/dict_from_pairs/dict_set_default_factory "
             "rt 符号走普通 SysV 编组（NATIVE_RT_PREFIXES）",
             "R60 P0 dictasm: DictTryGet asm 后端补全（值出口帧槽 idx 从 T 臂 load.slot 形状"
             "反推；gen_dict_tryget/slot_home_mop/dict_tryget_slot 落在 asm_sort.py 段，"
             "gen_call_rt 3 行特判），M2 pipe fail-closed 1->0",
             "R60 cov-eq: pa_set_eq/pa_range_eq/pa_str_eq_unknown/pa_percent_format rt 注册"
             "（追加在 asm_func.py 段尾，asm_emit.py 保持 1200 行硬限）",
             "R60 cov-gen2: pa_gen_next/pa_gen_send 普通 ABI 注册（next(生成器)/gen.send 调用面）；"
             "创建包装函数 is_gen_wrapper 跳过 GC 帧记录/槽扫描（stage0 cw->slot_owned 为空口径）",
             "R60 cov-set: pa_set_from_list/union/intersection/difference/symdiff(+update)/eq/cmp 与 pa_dict_remove/pop/popitem/pop_last rt 普通 ABI 注册（14 个；pa_dict_from_pairs 已由 B13 注册）；strdict_fast_shape 增补 set[str]（stage0 call_inst.cpp 同判据）；tuple 空/变长 owner kind 与 un.not 堆真值 asm 发射",
            "R60 cov-gen2: pa_gen_next/pa_gen_send 普通 ABI 注册（next(生成器)/gen.send 调用面）；"
            "创建包装函数 is_gen_wrapper 跳过 GC 帧记录/槽扫描（stage0 cw->slot_owned 为空口径）",
             "R60 itertools: pa_itertools_* rt 符号同一普通 ABI 注册；pa_truth_unknown "
             "注册 + GENERIC_RTS",
             "R60 cov-loop: pa_zipn_list/pa_list_reversed rt 注册 + unknown-index vreg 判据"
             "精确化（嵌套容器元素 unknown 不再误留索引；助手落 asm_sort.py，与 cov-set 的 "
             "gen_un_not_heap 同段）",
             "R61 M2: pa_list_min_i64/pa_list_max_i64（min/max AVX2 归约）与"
             "pa_str_iadd_slot（str 原地追加）普通 ABI 注册",
             "R61 T-COV B04: is_heap_truth_ty 不再剥 Optional（stage0 gen_branch/"
             "emit_truth 按原始 TyKind 判，Optional 走指针非零测试）；"
             "module_has_unknown_vreg 的 registry_rtfn 白名单补全（pa_str_eq_unknown/"
             "pa_any_* 等）；pa_any_setindex/pa_any_delindex 普通 ABI 注册（GENERIC_RTS）",
             "R61 B01: 类字段 field_heap=2（unknown 域字段：object/Any 注解与 None join "
             "隐式字段）的析构/GC 释放走 pa_rc_dec_unknown（stage0 codegen.cpp 口径）",
             "R61 T-COV B14: asm 侧补 pa_str_partition/pa_bytes_method/pa_bytes_hex/pa_list_sort/"
             "pa_list_count/pa_int_as_integer_ratio/pa_int_to_bytes/pa_dict_get_opt/pa_gen_close 的"
             "普通 ABI 直调与 pa_float_is_integer/pa_float_hex/pa_float_as_integer_ratio 的 f1 编组；"
             "pa_dict_get_opt 的 strdict 快入口；DictTryGet 在 -O0 setdefault 形态下的值出口槽反推"
             "（asm_sort 段）",
             "R61 M4（docs/arch/140-r61-m4-ra.md）：-O2 后端发射形态移植 —— 新增 asm_o2a.py/asm_o2.py 两段"
             "（入口别名 entry_ref/序言清零消除 slots_needing_zero/块布局省跳 next_block_is/\n"
             "-O2 相邻融合 fuse_*/global_imm_/跨块 vreg 提升 assign_global_vreg_regs/块内临时寄存器"
             "assign_block_temp_regs）；asm_func/asm_emit/asm_emit_alu/asm/asm_analysis/asm_parse_meta "
             "接线（-O0 路径零调用，产物逐字节不变）",
             "R61 T-COV B15: pa_list_prep / pa_bytes_at / pa_bytes_slice / pa_any_setindex rt 注册",
             "R61 T-COV B15 fix: index.set 的 pa_list_set 第 4 实参改用"
             "**新值**静态写入种类（idx_store_val_kind；此前误用容器元素种类）",
             "R62 qdebt: pa_dyn_check 注册进 GENERIC_RTS（stage0 RtFn::DynCheck i3："
             "(v, kind, cid) 三整型实参、void 返回，普通 ABI）",
             "R62 M4 下标子轨：新增 asm_o2_idx.py 段（-O2 发射档的 checked 下标内联"
             "快路径 —— gen_index_load opt>=1 边界检查+data 直取、gen_index_store opt>=1"
             " kind/位图/旧值释放快路径、gen_str_index_inline 的 pa_char_tab 直查；"
             "canonical -O0 路径零调用、产物逐字节不变）；asm_func.gen_inst 的两处"
             " 下标分派改调本段 gen_index_*_dispatch（前向引用 gen_index_get/set）",
             "R62 M4 devirt（docs/arch/143-r62-m4-devirt.md）：-O2 虚调用去虚拟化 ——"
             "新增 asm_o2_devirt.py 段（stage0 backend/vcall_inline.cpp gen_guarded_vcall："
             "叶子整数方法内联 int_leaf + INLINE_OPT P2 守卫直调）；asm_func.py 的 gen_vcall"
             "增加 keep_int_result/direct_fn 两参并由 gen_inst 先走 o2_try_guarded_vcall"
             "（-O0 路径零调用，产物逐字节不变）",
             # M4：layout 轨（块发射顺序重排）+ pin 轨（形参入口寄存器直通）。
             "R62 M4 layout（docs/arch/145-r62-m4-layout.md）：新增 asm_o2_layout.py 段"
             "（stage0 backend/layout.cpp compute_block_layout_plan 复刻 + block.cpp 发射"
             "顺序/对齐链）；asm_func/asm_o2a/asm_parse_meta/asm_o2 接线（-O0 零调用）",
             "R62 M4 pin：新增 asm_o2_pin.py 段（stage0 backend/param_pin.cpp 形参入口"
             "ABI 寄存器直通）；asm_analysis/asm_emit_alu/asm_func/asm_o2 接线",
             "R62 T-COV B05：asm_parse.parse_string_line/decode 按**字节**解析 IR string 池项"
             "（bytes 字面量原始字节非 UTF-8 时码点索引会错位）+ asm_func.u_utf8 改 "
             "s.encode() 字节口径；pa_file_readlines/pa_repr_set rt 注册",
             "ab99e077fd0692c9；R62 T-COV B12：func 行/形参列表闭合括号按嵌套深度配对"
             "（函数值形参类型 func(int, int) -> int 自带括号）+ pa_list_sorted_by/"
             "pa_list_sort_by_inplace 普通 ABI 注册",
             "R62 T-COV B18: pa_any_to_f64/pa_any_to_i64 进 GENERIC_RTS（unknown 域"
             "数值解盒普通 ABI：%rdi 实参、%xmm0/%rax 返回）+ 帧记录 unknown 借用槽"
             "判据（release 序列认 pa_rc_dec_unknown；无入口释放的 unknown 槽进 scan" "清单 orq $2）",
             "R63 M4 append 子轨：新增 asm_o2_append.py 段（-O2 list.append 内联快路径 ——"
             "stage0 backend/inline_containers.cpp gen_append_inline 的 ListAppend 分支："
             "容量/增量标记/kind 守卫 + data[len++]=v + 慢路径回落；asm_emit.gen_call_rt"
             "单点分派）；canonical -O0 路径零调用、产物逐字节不变",
             "R63 M4 fpslot：新增 asm_o2_fpslot.py 段（stage0 backend/regalloc_scan.cpp"
             " assign_slot_regs 的 hot_fp 频次路径 + regalloc.cpp fp_promoted_slots/"
             "slot_fpidx/build_fp_liveness/spill_fp_slots/reload_fp_slots + gen_block.cpp"
             " 逐指令 live-after 掩码（含别名 load 的 use 点修正）逐位复刻）；"
             "asm_parse_meta Func.fp_slots/fp_masks 字段、asm_analysis analyze_func 末尾"
             "调用 o2_fpslot_analyze、asm_func.emit_block 的 fpslot_patch_calls 单点接线"
             "（-O0 零调用，产物逐字节不变）",
             "R63 M4 RA: 帧记录 owned 清单按 lower 的 slot_owned 池重建"
             "（asm_o2.o2_frame_owned_overrides + asm_analysis 基础槽覆盖）；"
             "int 2 的幂除数/取模在目标寄存器时就地算 + 右操作数已在 %rax 的交换律"
             "Bin 换序就地算（asm_emit_alu，-O2 门控）",
             "R63 B02: 新增 asm_emit_fixed.py 段（norm_fixed_rax/gen_convert_fixed/gen_bin_fixed/gen_div_fixed = backend/int_fixed.cpp 的 -O0 复刻）；asm_emit_alu 的 convert/un/bin 分派接线",
             "asm_emit_alu 的 convert/un/bin 分派接线",
             "R63 B02: Optional[T] 槽/字段堆位按内层 T（asm_analysis.ty_class、"
             "asm_func.field_heap_of 剥 Optional）+ typing 注解别名类型文本按堆值口径",
             "R64 M4 caller-saved 子轨：新增 asm_o2_ra.py 段（stage0 backend/regalloc_temp.cpp\n"
             " assign_global_vreg_regs 的 caller-saved 变量池：块级 must-clean 破坏分析 + %r11\n"
             " 分配；PYADAMAS_RA_CALLER 门控默认关，-O0/-O1 产物逐字节不变）；asm_o2.py\n"
             " o2_assign_global_vregs 单点接线",
             "R64 M4: ord(s[i]) 融合（asm_o2_idx.o2_ord_fuse = stage0 "
             "inline_containers.cpp try_fuse_ord_index；-O2 门控，-O0 零调用）；"
             "native rt 浮点实参编组按 stage0 emit_arg 用 movsd（非 movapd）；"
             "can_fuse 的 gc_scan_slot_ 跨函数残留语义（生成器分支不重置，"
             "asm_analysis 复刻 = 生成器沿用上一个非生成器函数的 owned+scan 槽集）",
             "R64 T-COV: NATIVE_RT_PREFIXES 增补 pa_subprocess_/pa_popen_（混合"
             "整型/浮点实参编组走 native 路径，pa_subprocess_run 的 timeout 在 %xmm0）"
             "+ GENERIC_RTS 补 pa_str_wrap_list/pa_file_fileno（普通 ABI）",
            "R65 p0exc: GENERIC_RTS 补 pa_exc_accept（with 异常路径的独立异常"
            "作用域：无实参、返回 str*，普通 ABI）",
             "R66 M4 tan: 入口剥离 ENTRY_PEEL 移植（asm_o2a.o2_peel_plan/o2_peel_entry/o2_peel_body_entry/o2_peel_tail = stage0 backend/block.cpp 的序言前入口比较 + bb0 不发射 + 快速返回块 + 标签号/调试表/CFI 复刻；asm_func.emit_func 与 asm_o2_layout.lay_emit_func_blocks(skip0) 接线）；vreg 栈槽线性扫描补「跨块浮点 vreg 独占全函数区间」（src/backend/regalloc.cpp assign_vreg_slots 同口径）；asm_func 段尾 abel_gen_slots/abel_gen_frame_reset 挪入 asm.py 保持行限",
             "R66 M4 tan2: nonneg_slots 窗口复刻（for.cond/for.incr 形状识别 → 计数器槽 load.slot 打 nn，修 for_nested_if）；块内浮点临时池拷贝合并时的 dst_coalesced 门禁（backend/gen_block.cpp，修 fp_loop_sum 的 xmm1 中转）；无调用函数的跨块浮点 vreg 提升到 xmm8-15（regalloc_temp.cpp fp_promoted_vregs，修 fp_loop_sum 的 const 浮点跨块值）；行限：container_elem_kind/rec_off/emit_inc 从 asm_analysis 挪入 asm_o2a.py（顺序契约不变）",
             "R66 M4 tan3: str 常量比较快路径的基址复用（x 已在寄存器时直接作长度/data 基址、慢路再搬 %rdi；stage0 ops_cmp.cpp gen_cmp_strconst_branch，修 tuple_class_mixed）",
             "R67 M4 tail2: inline 追加槽 owned 标记交接（asm_o2a.INL_EXT_OWNED/UNK + "
             "inl_ext_reset/add/owned，opt_inline.inl_at 映射槽时登记、asm_o2."
             "o2_frame_owned_overrides 尾接读取；修 param_reassign_swap/str_cmp_lt_basic 帧记录）；"
             "index.get list 慢路径 call pa_list_get 不插 fpslot spill/reload"
             "（asm_o2_fpslot.fpslot_patch_skip；修 capture_float）",
             "R68 T-COV B05: 多继承 MRO —— asm 类元数据 mro 取 lower 的 CLASSES[i].mro"
             "（asm.py build_class_meta）；继承 vtable 槽祖先判据按 MRO 表"
             "（asm_func.ir_name_owned_by_ancestor）",
             "R68 M4 元数据交接: asm 侧帧记录 scan 清单按 lower slot_unknown 池重建"
             "（o2_base_frame_entries stage0 判据逐条）；临时区扫描位图补幽灵/内联"
             "追加 vreg 的 maybe-pointer 位（o2_scan_mask_mp）；opt_inline 追加"
             "vreg 位稀疏交接（inl_vmp_*）与 callee slot_unknown 精确池覆盖"
             "（inl_unk_fix）；-O0 零调用、canonical 产物逐字节不变",
               "R69 qdebt: GENERIC_RTS 注册 pa_any_index（stage0 RtFn::AnyIndex，"
               "普通 ABI；lower 侧 unknown 基座下标发射，IR/asm 契约）",
               "R69 M4 向量化最小子集：新增 asm_o2_vec.py 段（stage0 backend/vect 模板 A 的 SSE2/AVX2/AVX-512 三段发射复刻；asm_func.emit_block 块首分派 o2_vec_try；-O0 零调用）",
               "R69 T-COV B02: unknown 值域值面 —— 显式联合类型签名面（sup_ty/ann_union_join/type 文本）+ isinstance 窄化（narrow_isinstance/namedexpr）与 unknown 静态类型的 isinstance 运行期探针（pa_is_str/pa_is_seq/pa_is_dict/pa_is_complex/pa_any_is_float 注册为 GENERIC_RTS）+ unknown 接收者属性读 pa_dyn_get_attr（asm_analysis.ty_class/ty_maybe_pointer 把联合类型按 unknown 帧分类；corpus accepted 406->415，canonical 572/572 逐字节不变）",
               "R70 M4 vreg_nonneg 交接：新增 asm_nn.py 段（lower NN 池 + inline INL_NN 稀疏表 + -O2 div-const 判据覆盖；nn 文本重算从 asm_analysis 移入 asm_nn.py 保行限；-O0 零调用、canonical 产物逐字节不变），M4 566->567",
               "R70 B22: GENERIC_RTS 注册 pa_list_slice_del/pa_list_slice_assign"
               "（stage0 RtFn::ListSliceDel/ListSliceAssign，普通 ABI；lower 侧 del 切片/"
               "切片赋值发射，IR/asm 契约）",
               "R70 qdebt ptag: P3-1b 非 type_tags tag ABI 建模 —— unknown 槽形参函数双入口"
               "gadget（xorl %r11d/jmp \$pb/\$pt 标签）+ 序言 emit_ptag_param_load 装载形参 tag、"
               "直调 tag 数组写栈实参之后 + leaq %r11/call \$pt 入口、unknown 返回 %rdx 带 tag"
               "并在直调点读回（门控 tags_on(m)；type_tags 口径同形保留）。corpus asm 逐字节"
               "330->335（list_sort_key/stable_reverse_keys/sort_key_str_method/163/402）",
               "R71 classobj: pa_class_name_any/pa_class_repr 普通 ABI 注册"
               "（type[C] 值面 print/str/repr/__name__ 与 isinstance 类目标）；"
               "accepted 423->425",
               "运行时审计：嵌套 EH 按栈配对切分 LSDA 区间，保留 lambda 调试名",
               "R72 M4 debug_origin 交接：IRInst.origin 字段 + opt_inline 克隆传播 + "
               "unr_inst/rot_clone_inst 保留 + 末次 emit 前进程内池登记（ir_optmeta）+ "
               "asm_analysis.attach_dbg_origins 消费 + set_loc 去重按 (line, origin)、"
               "表项 .Lfnname 引 origin（asm.py）；origin 为 dataclass 必需字段（自举 dataclass"
               "展开只收字面量默认值），Inst 构造点显式传 -1；canonical -O0 零调用产物逐字节不变；"
               "M4 278/572 -> 567/572（99.1%，零新增失配）",
               "R73 M4 向量化模板 B/C（asm_o2_vec.py 段内增补，无新段/无重排）：模板 B = list 原地 map"
               "（kind/len/affine/别名守卫 + int 乘重建，SSE2/AVX2/AVX-512）→ list_nested_len；"
               "模板 C = jvec 物化 + 2^m 除法移位 int 归约（SSE2/AVX2）→ for_range_expr；"
               "逐字节复刻 stage0；-O0 零调用、canonical 674,953 行不变；M4 567->569（+2，零新增失配）",
               "R73 P0 type_tags: asm 侧补 stage0 P2 类型内省 tag 变体 —— "
               "pa_repr_any_t/pa_print_any_repr_t/pa_any_iter_list_t/pa_any_dict_items/"
               "pa_any_type_is 的 tag 实参（asm_sort.tag_rt_call）、间接调用按静态签名"
               "传 ptag 数组并读 %rdx 返回 tag（asm_sort.emit_indirect_ptag + "
               "asm_func.gen_call_indirect）、type_tags 档 const.none/bool 落 NONE(6)/"
               "BOOL(7) tag 与 unknown RC 堆判定 3..5/>=8（asm_emit_alu.gen_const、"
               "asm_sort.gen_rc_unknown_tagged）；契约档（TYPE_TAGS=0）产物逐字节不变",
               "R73 T-SPEED find_sub 去切片化：原实现每步切 s[i:i+n] 再整体比较"
               "（每次试探一次堆分配；analyze 相 asm_nn 的块名扫描按 store.slot×块 反复调用，"
               "L5 自编译 analyze 11.0s->3.5s）；改为首字符命中后逐字符比较（单字符比较走"
               "运行期驻留表、零分配），语义与切片整体比较逐位相同；canonical 572 例 IR/asm"
               "零 delta、L5 asm 逐字节不变",
               "R73 模块编译链：新增 asm_mod.py 段（模块 .s 的 init 包装器/ready 符号/"
               "类 vtable·own_slots·方法别名导出/__pa_init 序言 pa_gc_add_roots；入口 main "
               "包装器从 asm.py 尾段原样移入）；asm_parse_meta 增 MOD_* 模块模式状态与 "
               "mod_* 助手；asm_analysis.global_sym/asm.build_class_meta 按 MOD_SYM/模块"
               "运行时名取符号；非入口 pa_has_del_classes 发 weak。入口（canonical 572）"
               "发射文本逐字节不变；另修 canonical 质量债：move_fp 的 GPR 提升槽"
               "（unknown 槽）按位 movq、float 返回类型 + unknown vreg 的 %xmm0 位搬"
               "（原 any_callback_float_ret 的 movsd 操作数类型错误）；asm_emit 行限："
               "压缩既有注释回 1198 行（不搬段）",
               "R73 cov-b13: pa_repr_tuple/pa_hash_value 进 GENERIC_RTS + pa_hash_f64 的 GenRtF1"
               "编组（id(float)）；asm_emit.py 保持 1200 行硬限",
               "R73 T-COV B07/B08: 挂起点 handler rt（pa_handler_suspend/rearm/free）与"
               "pa_gen_throw 注册 + 生成器终结指令（gen.yield/await/rethrow/done）CFG 后继"
               "口径修正（与 stage0 regalloc.cpp succ 同口径）",
               "R73 cov-m1: asm_main.py 入口 main 尾段切出；cov-m1 的打印/内建 asm 注册",
               "R74 M4 向量化模板 D（asm_o2_vec.py 段内增补，无新段/无重排）：模板 D = "
               "enumerate 序列归约（j 副本槽/取值副本槽判据 + kind/affine/base 守卫 "
               "+ jvec 物化 + int 乘重建 + paddq 归约，SSE2 2-lane + AVX2 4-lane）；"
               "逐字节复刻 stage0；-O0 零调用、canonical 674,953 行不变；M4 569->570"
               "（+1，零新增失配）",
               "R74 M4 模板 E 新段：asm_o2_vec2.py（原地 map + 循环不变量下标广播"
               "的 SSE2 2-lane 复刻；asm_o2_vec.py 保持 <=1200 行切出续段，无重排），"
               "manifest 序 asm_o2_vec.py -> asm_o2_vec2.py -> asm_emit_alu.py；"
               "M4 570->571（+1，零新增失配）",
               "R74 M4 模板 F VECT 部分（asm_o2_vec2.py 段内增补，无重排）：双 list "
               "点积归约（kind/仿射/别名守卫 + SSE2 2-lane + AVX2 4-lane unroll4 "
               "多累加器 + AVX-512 8-lane 三段）；for_zip 的 VECT 块与 stage0 逐字节"
               "一致，但该例仍差 -O2 RA caller-saved 族（movq %rax,%r9 vs 落栈），"
               "M4 保持 571/572（零新增失配）",
               "R74 P0 optional_numeric_convert: pa_complex_new 按 stage0 GenRtF2 编组"
               "（两个 double 实参进 %xmm0/%xmm1，返回 complex* 在 %rax）；此前只注册"
               "GENERIC_RTS 走整型 ABI -> complex 构造值错（(2+0j) 变 5.99e-315j）",
               "R74 M4 RA: 新增 asm_o2_ra2.py 段（stage0 backend/regalloc_scan.cpp "
               "assign_slot_regs_linear + regalloc.cpp build_slot_liveness + "
               "regalloc_report.cpp linear_scan_pool 整型池/浮点池线性扫描；"
               "PYADAMAS_NO_RA 门控：未设置=生产默认档、=1=旧频次路径/契约 env）+ "
               "asm_analysis 槽提升分支/as​m_o2_fpslot 候选选择分支接线 + "
               "asm_o2_ra.py caller 池生产档默认开",
               "R74 T-COV: GENERIC_RTS 注册 file 方法余项/pa_range_contains/pa_any_to_big\n"
               "（普通 ABI 直调；canonical 契约档产物逐字节不变）",
              "R73 cov-m1: asm_main.py 入口 main 尾段切出；cov-m1 的打印/内建 asm 注册",
               "R75 realign-misc: GENERIC_RTS 补 pa_weakref_new/pa_weakref_get/pa_weakref_count（stage0 call_rt.cpp 的 i2/i1 普通 ABI 分组同口径）",
               "R75 realign-exc: frame-record owned_unknown 推导补 slot_unknown 历史位（堆槽出口释放为 pa_rc_dec_unknown 时 → orq $1）",
               "R75 M2: GENERIC_RTS 注册 pa_list_self_suffix（stage0 RtFn::ListSelfSuffix"
               " i3 普通 ABI；list_suffix 精化的 -O2 asm 发射口径）",
               "R74 modules2: asm 组新增段/编组调整",
               "R75: 裸 list data 寻址、tag/寄存器类别融合保护、字典出口、除余、浮点调用活跃性、super 动态分派；asm_data 切段",
               "R76: O2 动态下标和调用点标签、堆索引及整数实参活跃性",
               "R77: SysV 标量、借用缓冲区的 call.extern 编组与 bytes 零填充",
               "R78: tuple 堆字段、字典融合、类构造及 JSON/异常调用约定",
               "R79: 线程调用、无符号格式化与闭包生成器帧和环境槽",
               "R80: 挂起帧标签、实例字典与动态 ABI、闭包转发及 u64 浮点转换",
               "R82: 动态闭包参数表和子类完整字段释放",
               "R83: 按类表定义位置导出虚表、方法槽和自有槽表",
               "R84: 方法签名界限与优化档带标签追加",
               "R85: 复数运行时调用和生成器字段释放",
               "R86: 缓冲区浮点 ABI、函数字段、桥接及模式匹配",
               "R87: 系统浮点返回、列表写入和正则回调 ABI",
               "R88: 外部变量宽度与变参寄存器、日期/复数/大整数运行时接口",
               "R89: 布局字段寻址、动态 C 调用、生成器及模板接口",
               "db432bef0785685e",
               "R89 全覆盖：结构体按值调用、指针、回调桥及虚方法槽",
               "c52a972cc1e6faf4",
               "R90: 调试行记录按函数顺序线性发射",
               "70d3fb2eb39a913e",
               "R92: 线性窗口、稀疏活跃传播、堆式槽回收和向量门控",
               "a56d87dab5f27e1b",
               "R93: 静态汇编行复用与合并寄存器类型扫描",
               "3acd01b0f95c3ef6",
               "R94: 按块边界构造活跃区间、复用槽地址及分块发射",
               "c906448fac1754ed",
               "R95: 按整函数产生独立正文、调试和异常表并重定位序号",
               "dcf4002085ced1d8",
              "R104: 统一标量比较契约，目标层按语义选择条件码",
              "86b2c536c5124266",
              "R105: 显式构建上下文、文件级交接与依赖 ABI 隔离",
              "a06a337d4482b458",
              "R106: 降级结果持有类布局、导入与函数帧事实",
              "00eefd984145a267",
              "R107: 模块级目标类型、ABI 标记与共享表示规则",
              "ae38a61488b07f3d",
              "R108: 模块身份、输出计划与发射游标隔离",
              "5c19b45522e743de",
              "R110: 闭合接收者类型和连续乘加区间快路径",
              "10f59c3739499e02",
              "R111: 浮点窗口与有序标量归约",
              "0a20fab292df9e30",
              "R112: 索引寻址、受保护方法遍历与标量投影",
              "b51ca679938b899b",
              "R113: 字符条件追加与元组投影比较",
              "c23d247d6094bb04",
              "R114: 受限前向类型、循环读布局与整数值复用",
              "37f99d5eae7d35d1",
              "R115: 按使用关系共享整数投影、识别等价操作数",
              "ec80da04e680c8b3",
              "R116: 共享归约合法性、受保护对象聚合及保序浮点表达式",
              "098c7aff957e9fa3",
              "R117: O2 预填紧凑字符串哈希并保留默认字面量编码",
              "c37685a81cff7946",
              "R119: 对不逃逸的字符串列表证明值读取边界并选择连续存储",
              "4d974aa71578c486",
              "R120: 私有文本容器、受限读摘要与十进制拼接的单次分配",
              "c307c712023d9bc9",
              "R121: 只读跨度、跨函数标量上下文与借用物化",
              "6ae52a28e10e53da",
              "R123: 动态字典接收浮点字典时装箱值的运行库调用",
              "2b1e8437baa3c530",
              "R124: CFG 区间复用、稀疏局部分配和混合浮点安全区",
              "a95d553da93f30a4",
              "R125: 有界步幅更新、浮点链合并、只读投影直写",
              "75b0bfca1fffe30d",
              "R126: 紧凑递归帧、调用点基例和受保护的整数读合并",
              "3bb6116dd2a6d74b",
              "R127: 受保护的整数流、保序浮点归约与掩码迭代",
              "f99361025bc15f5c",
              "R128: 四路独立迭代、整数流宽度分派与受保护的字循环",
              "63530eb2bb644a4e",
              "R129: 真实应用收尾，受保护的字符批写、键更新与对象聚合",
              "f5824e78b4607811",
              "R133: 异常上下文与显式原因访问器 ABI",
              "794bc103db42a600",
              "R134: 字典隐式写槽来源和全档寄存器排除",
              "ced2a25dd0ba286a",
              "R135: 兼容增量目标读写共享同一地址的 IR",
              "9349fae0565ef8ee",
              "R139: 最小整数取余不触发商溢出",
              "85f80ee999259671",
              "R141: 迭代运行库调用与完成值标志",
              "ed794d1c8d590aaa",
              "R145: 注册动态下标解码运行库调用",
              "888877ba1c2547a1",
              "R145: TargetABI 抽象与 Win64 代码生成",
              "497d703430a8b2fc",
              "R146: 按调用约定拆分运行库发射",
              "5e03b699fbde3774",
              "R146: 后端内部谓词和分派成功标志使用 bool",
              "b6c929d99bed0e35",
              "R146: AST 审核局部布尔标记和稳定长度循环",
              "617381c479238512",
              "R146: 直接遍历、前后缀判断及布尔返回简化",
              "37f689d16e130644",
              "R146: 简化容器和字符串条件",
              "2875241571cd3d11",
              "R146: 直接比较标量以消除反向判断",
              "注释整理：移除轮次标签并修正旧 C++ 引用",
              "目标描述表：通用 TargetSpec 与驱动分派",
              "1bc1f9a412e7d136",
              "Win64 ABI 修复：pa_ptag TLS 改用 abi_tls、浮点 rt 编组、handler-hazard CFG 可达性",
              "2ac56ce22fcb14d6",
              "动态域 None/bool 规范单例盒：注册 pa_dyn_none/pa_dyn_bool/pa_dyn_is_bool/pa_dyn_from_optional/pa_dyn_to_optional 到 GENERIC_RTS；from_optional 保留静态 tag",
              "Win64 PaAnyPair 桥：pa_dyn_from_optional_t 改走 pa_dyn_from_optional_t_win",
              "2319480a402010a6",
              "按生产顺序覆盖定宽发射，补齐静态方法动态入口、导入槽与规范快速适配器",
              "b95bdc36bed4123c",
              "无优化规范输出沿用种子按块顺序的保护区分析，生产分配仍按控制流",
              "4b375fcc3f18fa10",
              "Win64 双字返回采用调用者栈上的对齐返回区，保留比较指令的标量 ABI",
              "391641616ff95c1f",
              "后端读取编译请求的帧布局、生成器与数值策略",
              "e6d8e491a43ab12f",
              "跨层名称与帧元数据读取归 shared facts",
              "a28b87bad462694b",
              "AArch64 Linux 标量 ABI、栈槽宽度与参数分配",
              "534d896a68a9ece2",
              "合流边复制的多定义值保留独立栈位置",
              "223b384fa2f7f521",
              "Machine IR: x86-64 selection, allocation, ABI and frame verification",
              "795b3ff106b345c8",
              "Runtime ABI: typed call catalog, complete argument lists and checked roots",
              "dae4a42db798fe9f",
              "Declare MachineInst slots in constructor order for monolithic builds",
              "2e22f3d992ffde63",
              "P14: independently verify x86 opcode selection and direct call signatures",
              "965d40954f897e74",
              "P22: slot alias rejects stores to other slots sharing a physical register; fpslot uses the same forward clobber helper",
              "ffde98730a08510b",
              "Guarded list fold: accept strictly balanced RC temp refs and empty cleanup only for integer list folds; require outer temp_len guard, slow-mode zero, local inner mark and no shared/scratch mark location",
              "3b45dbdfaee4aeb3",
              "P28: SysV linear_ra saved-register reuse uses per-register occupied CFG block bitsets with def-block inclusion and a same-block linear-envelope fallback; liveness bitmaps are released after use; Win64/other targets keep the old single-envelope path",
              "dbf2549688b5a435",
              "P29/P30: bounded local integer ALU machine scheduler (same debug line/origin windows, real scalar slot loads) and o2_vec3 SIMD template shard (body list-source, AVX2/AVX512 ISA and overflow-exit gates); scheduler runs before liveness/RA and rescans order metadata",
              "0d62022a9d2c0136",
              "P31: offline PGO shard (entry single-file x86_64 SysV O2/O3): block-entry counters via separate training helper, inspectable source/opt/target/CFG-bound profile, o2_layout branch-probability consumption at both call sites, no probes in final code; PGO+LTO explicitly rejected; P33: generic integer testq+jcc and affine mul/add/sub LEA selection; P34: packed FP window shard",
              "076053a960343850",
              "Win64 接入 O2 优化门控：machine_schedule、ra_reuse_saved、P33/P34 与 index.set 快路径（P28 的 Win64 旧单包络路径自此改为 CFG 位集；P30 SIMD 仍仅 SysV）",
              "76336351501fb539",
             "Win64 O2 后端优化/新分片及编译器内部 IR 字符串池原始字节直通（b05_asm_raw_str 经 object 槽直通，避免严格 UTF-8 decode）",
              "c90f3b91dd42ffc4",
              "动态方法/property 的 bool 返回值装箱与 vtable property 种类标志",
              "ea68914980154559",
              "模块未知索引保留判定纳入类型名/slice 运行期辅助入口",
              "2d406e2e21112565"),
    # P0（p0ir）：模块级 try 的 except-as 绑定名占 unknown 全局 + 出口
    # release_globals/release_heap_slots 口径；`b = []` 的 list[unknown] 洞与
    # 使用点细化（refine walker 从 lower_mod 移到 lower_op）；for-range 循环
    # 水位 mark/cleanup；表达式节点行号在 lower_expr 消费；PEP 758 多异常。
    "parser": ("R48 P0: PEP 758 except A, B: → TupleExpr；表达式节点 token 行号"
                "元数据（parse_subscript_slice/looks_like_genexp 移入 parser_atom "
                "保持 <=1200 行）",
                "R59 m4-parity: Node.dc_synth（dataclass 合成方法标记，prescan 把 __eq__ "
                "第二参钉成 unknown）",
                "R63 B02: assert 的 msg 存 group `msg:`（AST dump 只打 test，与 stage0 "
                "ast_dump 同形；降级期 lower_assert 求值 msg 转 str）",
                "R74 T-SPEED: Node 的 9 个「只在整体赋值路径出现/只有少量 append」的"
                "列表字段共享空列表哨兵（EMPTY_NODE_L/EMPTY_STR_L/EMPTY_INT_L）+ "
                "push_* 写时复制追加（patterns/pat_lines/branch_lines/exc_types 的"
                "append 改 COW）；exc_types 补显式字段声明（隐式字段初值推断只认"
                "字面量/形参/局部名）。L5 自编译一次省 ~500 万次空列表分配；产物逐字节不变",
                "7a86651d49b9255e",
                "R79: 模式字面量引号及守卫表达式",
                "R86: 分离导入原名与本地别名",
                "R89: 模板字符串标志与插值源码",
                "4c9cfffba6fa3f59",
              "R104: 统一标量比较契约，目标层按语义选择条件码",
              "81b150ee26437cc0",
              "R146: 按字面量模式识别增强赋值",
              "4457ad025bbe02bf",
              "R146: 简化容器和字符串条件",
              "注释整理：移除轮次标签并修正旧 C++ 引用",
              "dd2d02f633253862",
              "记录相对导入的前导点",
              "0a4de7588b778156",
              "P22 escape: record class keyword values in Node.kw_defaults as positive evidence for plain_base_free; class keyword parsing/traversal semantics unchanged",
              "2a5a628dbfb191f9"),
}


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def strip_headers(text):
    """剥离所有 R43/R39 段头块；返回 (body, r43数, r39数, 是否结构良好, 契约行数)。"""
    lines = text.splitlines(keepends=True)
    body = []
    inside = False
    cur = ""
    n43 = 0
    n39 = 0
    starts = 0
    ends = 0
    contract = 0
    bad = ""
    for ln in lines:
        s = ln.strip()
        if not inside and (s == R43_START or s == R39_START):
            inside = True
            cur = "r43" if s == R43_START else "r39"
            if cur == "r43":
                n43 += 1
            else:
                n39 += 1
            starts += 1
            continue
        if inside and (s == R43_END or s == R39_END):
            expect = R43_END if cur == "r43" else R39_END
            if s != expect:
                bad = "头块开始/结束标记不配对"
            inside = False
            ends += 1
            continue
        if inside:
            if "顺序契约：" in s:
                contract += 1
            continue
        body.append(ln)
    if inside:
        bad = "头块未闭合"
        return "".join(body), n43, n39, False, contract
    return "".join(body), n43, n39, (bad == "" and starts == ends), contract


def sha256(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def baseline_rel(name):
    return os.path.relpath(source_path(name), ROOT).replace(os.sep, "/")


def baseline_texts_batch(specs):
    """用单次 `git cat-file --batch` 批量读取基线文件，避免 Windows 上上百次 git show 进程开销。"""
    unique = list(dict.fromkeys(specs))
    if not unique:
        return {}
    keys = [rev + ":" + baseline_rel(name) for rev, name in unique]
    payload = ("\n".join(keys) + "\n").encode("utf-8")
    p = subprocess.run(["git", "-C", ROOT, "cat-file", "--batch"],
                       input=payload, capture_output=True)
    if p.returncode != 0:
        err = p.stderr.decode("utf-8", "replace")
        return {spec: (None, err) for spec in unique}
    data = p.stdout
    pos = 0
    out = {}
    for spec, key in zip(unique, keys):
        nl = data.find(b"\n", pos)
        if nl < 0:
            out[spec] = (None, "truncated cat-file header for " + key)
            break
        header = data[pos:nl].decode("utf-8", "replace")
        pos = nl + 1
        parts = header.split()
        if len(parts) >= 2 and parts[-1] == "missing":
            out[spec] = (None, "fatal: path does not exist: " + key)
            continue
        if len(parts) != 3:
            out[spec] = (None, "unexpected cat-file header for " + key + ": " + header)
            continue
        try:
            size = int(parts[2])
        except ValueError:
            out[spec] = (None, "bad cat-file size for " + key + ": " + header)
            continue
        blob = data[pos:pos + size]
        pos += size
        if pos < len(data) and data[pos:pos + 1] == b"\n":
            pos += 1
        out[spec] = (blob.decode("utf-8", "surrogateescape"), "")
    return out


def baseline_text(rev, name, cache=None):
    if cache is not None and (rev, name) in cache:
        return cache[(rev, name)]
    rel = baseline_rel(name)
    p = subprocess.run(["git", "-C", ROOT, "show", rev + ":" + rel],
                       capture_output=True)
    if p.returncode != 0:
        return None, p.stderr.decode("utf-8", "replace")
    return p.stdout.decode("utf-8", "surrogateescape"), ""


def top_names(text):
    tree = ast.parse(text)
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.append(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


# 精确登记导入表到记录的迁移。只允许替换根提交中的连续声明块，
# 新顶层名仍参与原序检查；禁止旧表复活或记录字段丢失。
IMPORT_DECLARATIONS = (
    ("lower_remap_literal", ""),
    ("gen_snap_slot_of", ""),
    ("spill_vregs_of", ""),
    ("spill_reads", ""),
    ("spill_bbs", ""),
    ("spill_state_of", ""),
    ("spill_rec", ""),
    ("fn_def", "builder_def"),
    ("fn_emit", "builder_emit"),
    ("rt_args", ""),
    ("lower_nn_vreg_text", ""),
    ("rec_text_vreg rec_text_slot rec_text_arg_vreg rec_text_call_arg rec_bin_add_args rec_store_slot_val", ""),
    ("ir_remap_bb_text", "ir_remap_bb"),
    ("borrow_vregs_in borrow_operands", "borrow_operands rec_slot rec_value"),
    ("borrow_call_vregs borrow_comma_vreg borrow_index_base", ""),
    ("devirt_num devirt_after devirt_last_vreg devirt_call_callee devirt_call_args", ""),
    ("CLASSES CLASS_TYS SLOT_NAMES SLOT_VALS CUR_PARAM0 SEALED_CIDS CLASS_MAP", "ClassRegistry"),
    ("cls_clear", ""),
    ("PY_CLI_STDLIB", ""),
    ("VS_CACHE", ""),
    ("DYN_SITE_N", ""),
    ("list_inner_ty", ""),
    ("tuple_elem_tys", ""),
    ("dict_val_ty", ""),
    ("ContainerType parse_container_type dict_key_ty list_elem_ty_of", ""),
    ("set_elem_ty", ""),
    ("LOWER_IRMOD_POOL lower_irmod_pool", ""),
    ("lower_big_pool", ""),
    ("STRUCTS ST_SIZE ST_ALIGN ST_FIRST ST_N ST_F_NAMES ST_F_TYS ST_F_OFFS ST_F_SIZES "
     "ST_F_KINDS ST_UNION ST_PACKED struct_clear", ""),
    ("CABI_ALIASES CABI_NAMES CABI_SIGS CABI_VALUES CABI_VARARGS CABI_PNAMES CABI_RET_ELEMS "
     "CABI_STRUCTS CABI_RETS", ""),
    ("IMP_FN_NAMES IMP_FN_RETS", ""),
    ("LANG_GAPS TYPE_TAGS", ""),
    ("lg_on lower_type_tags", ""),
    ("lg_binding_of lg_is_dc_import lg_emit_dc_import", ""),
    ("LOCAL_DC_QUAL", ""),
    ("DC_EXPANDED", ""),
    ("ABS_OWN ABC_BASED abs_reset", ""),
    ("COMP_SLOT_NAMES COMP_SLOT_TYS COMP_SLOT_VALS comp_scope_push", "comp_scope_push"),
    ("GEN_STATE_HS GEN_STATE_HL gen_state_snap_init gen_snap_grow", "gen_state_snap_init"),
    ("LOWER_CFG PROG_FLAGS lower_set_opt_level lower_opt_level lower_set_target_win64 lower_is_win64", ""),
    ("BIG_POOL intern_big", "intern_big"),
    ("DYN_BOX_SITES dyn_box_reset dyn_box_note", ""),
    ("EXIT_DEC_ELIDE_CACHE EXIT_DEC_DEFAULT exit_dec_elide_on rc_dec_exit", "rc_dec_exit"),
    ("fn_index_update fn_find", "fn_find"),
    ("EV_FI EV_POS EV_TY EV_BAD infer_ev_reset infer_ev_bad infer_ev_add", "infer_ev_add"),
    ("LH_FILLS LH_APPLIED store_field_unknown lh_reset lh_set lh_get", "store_field_unknown"),
    ("TW_V TW_T typed_container_want", "typed_container_want"),
    ("CM_FI CM_NM cm_reset cm_func_add", "cm_func_add"),
    ("EARLY_BLOCKS EARLY_FNS EARLY_OWNED LEAK_BLOCKS LEAK_OWNED owned_snapshot", "owned_snapshot"),
    ("lower_list_suffix_on list_suffix_refine_fn", "list_suffix_refine_fn"),
    ("BBlk ChildCaps", "BBlk ClosureEntry closure_index ChildCaps"),
    ("fn_find_at PRECOMP_PARENT PRECOMP_CUR precompute_funcs", "fn_find_at precompute_funcs"),
    ("pymod_source_rel pymod_reset pymod_alias_add", "pymod_source_rel pymod_alias_add"),
    ("ft_imp_member ft_reset FtSig", "ft_imp_member FtParameter FtSig"),
    ("FT_W_KIND FT_W_IDX FT_W_LABEL FT_W_RET FT_W_PT FT_W_BOUND FT_W_META FT_W_SIG "
     "FT_W_FTY FT_W_LINE FT_NODE_N FT_NODE_P FT_BIND_N FT_BIND_FI ft_node_plan ft_node_set_plan",
     "FtWrapper ft_node_plan"),
    ("infer_assert_narrow_glob TYPING_SEEDED typing_seed", "infer_assert_narrow_glob typing_seed"),
    ("hoist_add_name DECOR_REBOUND FNVAL_DEF_N FNVAL_DEF_I fnval_def_reset",
     "hoist_add_name fnval_def_reset"),
    ("decorator_apply_name DECOR_VALUE_TY_N DECOR_VALUE_TY_T decor_value_ty_reset",
     "decorator_apply_name decor_value_ty_reset"),
    ("MOD_RES_M MOD_RES_N MOD_ITEM_M MOD_ITEM_N MOD_IMP_FN_N MOD_IMP_FN_M MOD_IMP_FN_F "
     "MOD_ALIAS_N MOD_ALIAS_M MOD_GLOB_N MOD_GLOB_T",
     "NATIVE_MODULE NATIVE_FUNCTION NATIVE_CONSTANT NATIVE_CLASS NATIVE_FACTORY NATIVE_COLLECTION"),
    ("mod_imp_fn_find mod_native_reset mod_func_ty_text", "mod_imp_fn_find mod_func_ty_text"),
    ("mod_call COLL_IMP_N COLL_IMP_M coll_is_member", "mod_call coll_is_member"),
    ("NAT_MODFN NAT_IMP_N NAT_IMP_M NAT_IMP_C NAT_IMP_FN_N NAT_IMP_FN_M NAT_IMP_FN_F "
     "natcls_reset natcls_row_parts", "NAT_MODFN natcls_row_parts"),
    ("gen_funcdef local_native_imports restore_bindings leave_local_imports compile_fn",
     "gen_funcdef compile_fn"),
    ("PY_CUR_MOD PY_DEFV_KEY PY_DEFV_VAL", "PyModuleSource"),
    ("PYMOD_N PYMOD_S PY_ALIAS_N PY_ALIAS_M PY_ITEM_N PY_ITEM_B PY_LOADED PY_ROOTS "
     "PY_RES_M PY_RES_N PY_FN_KEY PY_FN_PARAMS PY_FN_DEFS PY_FN_PNAMES PY_FN_RET "
     "PY_CNST_KEY PY_CNST_TY PY_CLS_KEY PY_FROM_N PY_FROM_MOD PY_FROM_MEM PY_FROM_KIND "
     "PY_FROM_TY PY_ANN_LOC_N PY_ANN_LOC_M PY_ANN_SRC PY_ANN_CLS PY_ANN_SAVE pymod_ann_reset",
     "PY_MODULE_PATHS PyClassField PyEnumEntry PyClassLayout PyModuleMethod PyMethodSlots "
     "PyImportContext PY_UNBOUND PY_NO_MEMBER"),
    ("PM_C_KEY PM_C_MOD PM_C_NAME PM_C_BASE PM_C_BAD PM_C_EXC PM_C_RICH PM_C_DYN "
     "PM_C_NODE PM_C_FBASE PM_C_FNAMES PM_C_FTYS PM_C_MS PM_C_MN PM_C_IMFN PM_C_IMTY "
     "PM_M_NAME PM_M_KIND PM_M_SLOT PM_M_PTYS PM_M_PNAMES PM_M_DEFS PM_M_RET PM_M_RET_ANN "
     "PM_SLOT_MOD PM_SLOT_KEY PM_SLOT_VAL PM_TY_NAME PM_TY_CI pymodcls_reset pymodcls_mangle",
     "pymodcls_mangle"),
    ("FT_GLOB FT_IMP_N FT_IMP_M ft_native_member", "FT_GLOB ft_native_member"),
    ("IT_GLOB IT_IMP_N IT_IMP_M it_native_member", "IT_GLOB it_native_member"),
    ("it_reset", "pymod_intrinsic_member"),
)


# Each relocation has a unique destination. Validate it before comparing the
# remaining declarations in their original relative order.
MODULE_MOVES = {
    "asm": {
        "shared_facts.py": "extern_global_name EXC_TYPE_NAMES inl_unk_fix u_utf8",
        "asm_o2_fpwin.py": "fp_window_end",
    },
    "pa_compiler": {
        "lower_syntax.py": "unsup head_args grp maybe_grp leaf_name is_float_text const_kind str_const_value",
    },
    "lower": {
        "shared_facts.py": "EXC_TYPE_NAMES u_utf8",
        "shared_type_rules.py": "FunctionInfo",
        "lower_syntax.py": "unsup head_args grp maybe_grp",
        "lower_builder.py": "fn_alloc fn_term is_noreturn_rt builder_def builder_emit fn_new_block fn_switch fn_slot_new fn_slot_find",
        "lower_ownership.py": "param_slot_stored release_heap_slots lower_owned_facts",
    },
}


def module_move_contract(group, baseline, current):
    expected = baseline.copy()
    if group == "desugar":
        for name in ("name_of", "has_group"):
            renamed = "desugar_" + name
            if expected.count(name) != 1 or name in current or current.count(renamed) != 1:
                raise ValueError(f"invalid desugar rename: {name} -> {renamed}")
            expected[expected.index(name)] = renamed
    local = set(group_files("pc" if group == "pa_compiler" else group))
    for target, symbols in MODULE_MOVES.get(group, {}).items():
        moved = top_names(read_text(source_path(target)))
        for name in symbols.split():
            if expected.count(name) != 1 or moved.count(name) != 1 or current.count(name) != int(target in local):
                raise ValueError(f"invalid declaration move: {group}.{name} -> {target}")
            expected.remove(name)
    if group == "lower":
        # Both copies delegated to refine_stmts; retain exactly the one in call_b.
        if expected.count("refine_empty_globals") != 2 or current.count("refine_empty_globals") != 1:
            raise ValueError("invalid refine_empty_globals consolidation")
        expected.remove("refine_empty_globals")
    return expected


def import_record_contract(baseline, rebuilt, current):
    # 不允许恢复旧全局上下文，或者根提交之后添加的旁路平行表。
    retired = [n for n in current if n == "PY_IMPORTS" or
               n.startswith(("PM_C_", "PM_M_", "PM_SLOT_", "PM_TY_", "FT_W_", "FT_BIND_", "FT_NODE_"))]
    if retired:
        raise ValueError(f"retired global state reintroduced: {retired}")
    expected = baseline.copy()
    for old, new in IMPORT_DECLARATIONS:
        before, after = old.split(), new.split()
        start = expected.index(before[0])
        if expected[start:start + len(before)] != before:
            raise ValueError(f"baseline declaration block changed: {old}")
        if (set(before) - set(after)).intersection(current):
            raise ValueError(f"retired import table reintroduced: {old}")
        if any(current.count(name) != 1 for name in after):
            raise ValueError(f"missing or duplicate replacement: {new}")
        expected[start:start + len(before)] = after

    records = {
        "Rec": "op dst args dash operands uses text encoded typ line",
        "ClosureEntry": "name ty annotated slot",
        "ChildCaps": "name entries",
        "ClassRegistry": "items names declared by_name slot_index slots",
        "Cls": "abstract_methods sealed field_index method_index resolved_index body_plans",
        "BodyPlan": "facts pnames captures cells checked_cells child_caps order return_type receiver factory scope",
        "Env": "receiver_type class_receiver",
        "IrFn": "captures cells child_caps ownership suspend_slots suspend_lands",
        "SlotOwnership": "acquired dynamic borrowed refined written_params",
        "ReleaseSites": "blocks functions owned pending_blocks pending_owned",
        "IrMod": "imports wrappers scanning_parent fn_defaults rebound decor_types semantic options releases "
                 "dynamic_sites body_roots body_plans",
        "FtParameter": "name ty kind default",
        "FtSig": "params ret",
        "FtWrapper": "kind idx label meta sig original bound fty node",
        "PyModuleSource": "name path defaults",
        "PyImportItem": "mod bind",
        "PyMemberRef": "mod member kind",
        "PyFunctionSignature": "key params defaults names ret",
        "PyModuleConstant": "key ty",
        "PySymbolBinding": "name mod member kind ty native_qualifier modules slot",
        "PyImportScope": "symbols wrappers",
        "PyAnnotationScope": "path imports",
        "PyClassField": "name ty",
        "PyEnumEntry": "name value",
        "PyClassLayout": "mod name key ty node parent unsupported is_exc rich dynamic is_enum "
                         "match_args members field_base fields implicit attributes method_start method_count",
        "PyModuleMethod": "owner slot_key name kind slot signature annotation",
        "PyMethodSlots": "by_name by_slot next_slot",
        "PyImportContext": "source scopes annotations annotation_classes loaded roots star_names "
                           "classes layouts methods layout_index short_names slot_spaces "
                           "functions fn_index constants const_index typing_seeded callback_rows callback_modules "
                           "declared_returns registry",
    }
    check_record_fields(rebuilt, current, records)
    for target, fields in {
        "shared_type_rules.py": {
            "FunctionInfo": "parent wrapper params abi_return call_result implicit_none free_names locals",
            "FunctionFacts": "types names type_ids annotations declared_globals",
            "TypeContext": "ids nodes",
            "TypeDescriptor": "kind text result args tuple_fixed tuple_variadic",
            "BindingScope": "names types slots",
            "CDeclarations": "aliases structs index rows layouts layout_ids win64 has_callback stdlib",
            "CDeclaration": "key signature value params varargs pointee result_struct",
            "CField": "name ty kind offset size",
            "CLayout": "name union packed size align fields",
            "SemanticModel": "scopes names signatures types functions variables evidence fills applied dynamic_big "
                             "param_names param_meta context_names context_functions c_imports dataclasses local_names "
                             "signatures_ready binary_results",
            "ParameterEvidence": "rejected positions index",
        },
        "shared_operands.py": {
            "IROperands": "slot global_id literal target target2 function method class_id module_id "
                          "frame offset state immediate symbol",
        },
        "ir_model.py": {
            "IRInst": "dst dash op args operands uses typ line origin rw_slot guarded_index",
        },
        "shared_facts.py": {
            "LowerOptions": "level win64 list_suffix exit_elide stdlib",
            "LoweringFacts": "dyn_box_sites type_tags language_gaps",
        },
    }.items():
        text = read_text(source_path(target))
        check_record_fields(text, top_names(text), fields)
    return expected


def check_record_fields(rebuilt, current, records):
    for node in ast.parse(rebuilt).body:
        if not isinstance(node, ast.ClassDef) or node.name not in records:
            continue
        fields = {stmt.target.attr for method in node.body
                  if isinstance(method, ast.FunctionDef) and method.name == "__init__"
                  for stmt in method.body if isinstance(stmt, ast.AnnAssign)
                  and isinstance(stmt.target, ast.Attribute)
                  and isinstance(stmt.target.value, ast.Name) and stmt.target.value.id == "self"}
        missing = set(records.pop(node.name).split()) - fields
        if missing or current.count(node.name) != 1:
            raise ValueError(f"invalid import record {node.name}, missing={sorted(missing)}")
    if records:
        raise ValueError(f"missing import records: {sorted(records)}")


def _check_one_group(entry, base_cache):
    group, rev, base_name, old_parts, baseline_parts = entry
    lines = []
    err_lines = []
    bad = 0
    parts = group_files("pc" if group == "pa_compiler" else group)
    lines.append("== " + group + " (基线 " + base_name + " @" + rev + ") ==")
    lines.append("%-22s %6s  %-16s %s" % ("part", "lines", "sha256[:16]", "header/契约/行限"))
    cat = []
    total = 0
    for name in parts:
        path = source_path(name)
        if not os.path.isfile(path):
            err_lines.append("FAIL: missing " + path)
            return lines, err_lines, 0, 2
        text = read_text(path)
        body, n43, n39, hdr_ok, contract = strip_headers(text)
        nl = len(text.splitlines())
        total += nl
        tag = "OK" if hdr_ok else "BAD-HEADER"
        tag += "/契约OK" if contract == 1 else "/缺顺序契约"
        tag += "/<=%d" % FILE_LIMIT if nl <= FILE_LIMIT else "/超行限"
        lines.append("%-22s %6d  %-16s %s" % (name, nl, sha256(body)[:16], tag))
        if not hdr_ok or contract != 1 or nl > FILE_LIMIT or n39 != 0:
            bad += 1
        cat.append(body)
    rebuilt = "".join(cat)
    if rev == BASELINE_REV:
        # 净仓重建：基线 = 根提交里的当前拆分段按序拼接（剥掉头块）。
        chunks = []
        for op in baseline_parts:
            t, err = baseline_text(rev, op, base_cache)
            if t is None:
                err_lines.append("FAIL: cannot read baseline part " + op + ": " + err)
                return lines, err_lines, 0, 2
            body, _a, _b, ok, _c = strip_headers(t)
            if not ok:
                err_lines.append("FAIL: baseline part " + op + " header block malformed")
                return lines, err_lines, 0, 2
            chunks.append(body)
        base = "".join(chunks)
    elif old_parts is None:
        base, err = baseline_text(rev, base_name, base_cache)
        if base is None:
            err_lines.append("FAIL: cannot read baseline " + base_name + ": " + err)
            return lines, err_lines, 0, 2
    else:
        # 已有拆分链：基线 = 旧拆分段按序拼接（剥掉旧头块）。
        chunks = []
        for op in old_parts:
            t, err = baseline_text(rev, op, base_cache)
            if t is None:
                err_lines.append("FAIL: cannot read baseline part " + op + ": " + err)
                return lines, err_lines, 0, 2
            body, _a, _b, ok, _c = strip_headers(t)
            if not ok:
                err_lines.append("FAIL: baseline part " + op + " header block malformed")
                return lines, err_lines, 0, 2
            chunks.append(body)
        base = "".join(chunks)
    expected = base
    exact = rebuilt == expected
    same = exact
    override = POST_SPLIT_EDITS.get(group)
    # 白名单值 = (原因, sha256[:16])；原因允许按追加多段描述字符串。
    if not same and override is not None and sha256(rebuilt)[:16] == override[-1]:
        # split 之后登记过的合法代表性改动：仍要求「当前内容指纹 == 登记值」，
        # 任何新的改动都会重新变成 MISMATCH（强制同步白名单）。
        same = True
    tag = "EQUAL(逐字节)"
    if same and not exact:
        tag = "EQUAL(含后置改动)"
    lines.append("  parts=%d lines=%d | rebuilt sha256=%s | baseline sha256=%s | %s" %
                 (len(parts), total, sha256(rebuilt)[:16], sha256(base)[:16],
                  tag if same else "MISMATCH"))
    if same and not exact:
        lines.append("  （后置改动白名单 %s: %s）" % (group, override[0]))
    if not same:
        bad += 1
        a = rebuilt.splitlines()
        b = base.splitlines()
        for i in range(min(len(a), len(b))):
            if a[i] != b[i]:
                lines.append("  first diff line %d: rebuilt=%r baseline=%r" % (i + 1, a[i], b[i]))
                break
        if len(a) != len(b):
            lines.append("  line count rebuilt=%d baseline=%d" % (len(a), len(b)))
    try:
        na = top_names(rebuilt)
        nb = top_names(base)
        if group == "lower" and same and not exact:
            nb = import_record_contract(nb, rebuilt, na)
        if same and not exact:
            nb = module_move_contract(group, nb, na)
    except (SyntaxError, ValueError) as e:
        lines.append("  FAIL: AST or declaration contract: " + str(e))
        bad += 1
        na = []
        nb = []
    if na != nb:
        # 后置改动登记组允许「新增顶层名」（新拆段/新函数），但基线名序列
        # 必须原序保留（无丢名/无重排）。
        if same and not exact:
            ok_seq: int = 1
            pos: int = 0
            for bn in nb:
                while pos < len(na) and na[pos] != bn:
                    pos += 1
                if pos >= len(na):
                    ok_seq = 0
                    break
                pos += 1
            if ok_seq == 1:
                lines.append("  顶层名字: %d -> %d（后置改动新增 %d 个；基线序列原序保留）"
                             % (len(nb), len(na), len(na) - len(nb)))
            else:
                bad += 1
                lines.append("  FAIL: 顶层名字序列不一致 rebuilt=%d baseline=%d"
                             % (len(na), len(nb)))
        else:
            bad += 1
            lines.append("  FAIL: 顶层名字序列不一致 rebuilt=%d baseline=%d" % (len(na), len(nb)))
    else:
        lines.append("  顶层名字: %d 个，序列与基线一致（无重名/丢名）" % len(na))
    lines.append("")
    return lines, err_lines, bad, 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true", help="只打印组级结论")
    ap.parse_args()
    specs = []
    for _group, rev, base_name, old_parts, baseline_parts in GROUPS:
        if rev == BASELINE_REV:
            specs.extend((rev, op) for op in baseline_parts)
        elif old_parts is None:
            specs.append((rev, base_name))
        else:
            specs.extend((rev, op) for op in old_parts)
    base_cache = baseline_texts_batch(specs)
    with ThreadPoolExecutor(max_workers=min(len(GROUPS), os.cpu_count() or 1)) as pool:
        results = list(pool.map(lambda entry: _check_one_group(entry, base_cache), GROUPS))
    bad = 0
    for lines, err_lines, gbad, fatal_rc in results:
        for ln in lines:
            print(ln)
        for el in err_lines:
            print(el, file=sys.stderr)
        if fatal_rc:
            return fatal_rc
        bad += gbad
    if bad:
        print("selfhost_split_check: FAIL (%d)" % bad, file=sys.stderr)
        return 1
    print("selfhost_split_check: OK（6 组拆分段逆变换 == 基线原文件逐字节 + 顺序契约齐全 + 行限）")
    return 0


if __name__ == '__main__':
    sys.exit(main())
