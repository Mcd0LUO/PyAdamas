# R99 P0：短程序逐阶段计时

[R98](202-r98-native-gates.md) 的单代冷自编在第 31 秒完成，双档语料到第 122 秒才结束。本轮先测，不改变编译算法、常驻进程、模块缓存、生产运行库或验收入口。

## 结论

- 普通短程序先测链接改进。40 例历史耗时分层样本中，最终链接占累计构建时间 44.58%，外部汇编 5.63%，启动到驱动入口 9.66%。两档分别看，链接在 O0 占 58.14%、O2 占 36.15%。减少链接等待可能比直接引入常驻工作进程更有效。这里测到的是 `cc` 命令整体，不代表所有时间都花在 `ld`。
- 另选 R98 的 O2 最慢六例，在本次四路窗口仅看 O2，优化占 51.81%，链接 9.16%，启动 1.53%。这批程序优先按优化遍和函数细分，不用它们代表常规短程序。
- 额外发现一项优先调查的正确性风险：O0 冷暖模块缓存会使一个程序的入口汇编发生变化，详见下方。无证据表明此次输出已错误。

## 如何使用

在 Linux x86-64 的原生构建目录上运行。首次生成独立计时编译器，耗时不计入程序样本。新目录和新报告名可避免覆盖既有结果。

```bash
bash tools/checkall.sh --dev
python3 bootstrap/profile_short.py --prepare --probe build/phase-probe \
  --case 01_basics.py --case 54_stdlib.py --entry --repeat 3 --json build/phase-first.json
python3 bootstrap/profile_short.py --probe build/phase-probe --jobs 8 --entry \
  --json build/phase-micro.json
python3 bootstrap/test_profile_short.py
```

不指定用例时使用六例微验；可多次传 `--case`，指定 `--lane native|standalone|both`、`--opt 0|2`。默认跑两个入口、两档，`--jobs` 并行单位是程序 × 入口 × 档次，组内始终串行，默认一次一组。每组的第一对用两个独立的空模块缓存，后续各自复用。反转前后顺序并跨用例平衡。`fresh` 仅指模块缓存初始为空，不指冷 OS 页缓存；`reuse` 也不意味着无依赖程序发生过命中。

[测量工具](../../bootstrap/profile_short.py) 使用与生产相同的 19 分区计划，在内存中只向真实函数体插入单调时钟时间戳，再以当前候选构建副本。只支持这里实际测量的串行编译器子进程；`--jobs` 是多个进程组并发，并非单文件并行。源指纹、工具版本或锚点不一致时拒绝继续，需在新目录重建探针。构建阶段读源码指纹，复用阶段核对计时工具、基线、计时版和运行库 SHA-256。

同一组内基线和计时版各编译一次，逐对比较常规 ELF 的 SHA-256，相同后运行一次并核对用例预期输出。使用隔离的原生安装包、同一用例环境、超时和输出上限。独立入口仍经原有包装器，而非把原生结果当成独立结果。任一编译失败、计时段缺失、标记异常或程序输出不匹配均不写通过报告。

可选的 `--entry` 用原编译器额外构建诊断 ELF，使用 [GNU 链接包装](../../bootstrap/profile_entry.c) 测进程进入 `main`、完成参数注册、从 `main` 正常返回。它不进入编译计时，不替换原始可执行文件。标记在返回后输出，移除标记后仍核对原始预期。非正常返回或提前直接退出的程序可能没有完整标记，此时不应伪造时间；可关闭 `--entry` 只测普通运行总墙钟。

## 四组结果

同一台 Xeon Gold 6252，Linux x86-64，GCC 15.2、GNU ld 2.46，`taskset -c 40-47,88-95`，`CCACHE_DISABLE=1 CXX=/nonexistent-cxx`。固定八个物理核含 SMT 同胞，不是独占主机。每组包括原生、独立入口及 O0、O2；首次 + 两次复用。样本单位是一对编译，非一轮闸门。耗时列为基线编译与正常执行的中位数（ms），阶段百分比为该组计时版各阶段纳秒之和 / 所有构建纳秒之和；并发任务会有重叠。末列是两版构建时间总和之比减一，负值也保留，不解释为探针提速。

| 样本 | 配对数 | 构建 ms | 运行 ms | 启动 % | 汇编 % | 链接 % | 优化 % | 配对总差 % |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 16 例，单路 | 192 | 180.24 | 8.60 | 12.99 | 10.86 | 42.13 | 13.46 | 0.288 |
| 16 例，八路 | 192 | 160.72 | 4.18 | 10.24 | 6.27 | 45.51 | 15.8 | 0.095 |
| 40 例分层，八路 | 480 | 131.19 | 4.20 | 9.66 | 5.63 | 44.58 | 18.15 | -0.026 |
| 6 例慢集，四路 | 72 | 705.63 | 16.35 | 2.2 | 9.06 | 13.14 | 36.77 | -0.249 |

合计 62 个不同程序、936 对构建，原版先运行 468 对。每对 ELF 身份及正常运行均通过；另有 936 次程序入口诊断运行通过。四组累计计时偏差绝对值均小于 0.3%，这是本机观测差，不能保证单次误差或将结果直接换算为合并档提速。未运行全量或三代发布验收，生产编译器和 `rt.o` 与 R98 均由 `cmp` 验证未变。

16 例单路基线构建中位数 180.24 ms；计时版最终链接中位数 84.32 ms，启动 22.47 ms，汇编 18.96 ms。前端词法 1.20 ms、语法 2.23 ms、脱糖 0.80 ms。程序实跑墙钟中位数 8.60 ms；诊断运行分段中位数分别为启动 3.69 ms、运行库初始化 0.14 ms、用户代码 0.15 ms、退出等待 4.35 ms。不同量的中位数不能直接相加。启动和等待包含进程调度及测试运行器的开销。

40 例分层组的原生 O0 / O2 首次启动中位数为 13.59 / 13.72 ms，独立入口为 22.91 / 22.60 ms。首次编译和复用编译的链接占比分别为 36.96% 和 49.76%。慢集 6 例两档合计首次/复用的基线构建中位数为 1683.75 / 613.59 ms。缓存带来的差异不能外推到没有依赖的程序。

## 各字段的边界

- `startup`：父进程启动命令之前到编译器驱动 `main` 第一条标记；包括动态加载、运行期和模块初始化、包装器及调度。`driver` 为其余驱动调度，`exit` 从最后标记至父进程收回子进程。
- `read`、`lex`、`parse`、`desugar` 分开计时。`check` 是预检查、重置与预扫描；`imports` 包含 C 接口和内建模块绑定，`interfaces` 是源码模块接口预载。内建签名已固化于表，不虚构每次从磁盘加载签名的独立阶段。导入过程中嵌套的解析归入对应扫描阶段。
- `infer` 包含类和函数声明、参数/返回类型推断及校验、全局布局；`lower` 包含 IR 降级及与其融合的语义操作。`opt` 只在 O2 发生，含元数据交接；O2 单看四十例分层为 29.44%。`ir_output` 包含可选 IR 写盘。
- `backend_prep` 是 IR 接收、重扫与后端元数据；`emit` 是分析与汇编文本发射；`asm_output` 是写出汇编。`dependencies` 包含依赖闭包、模块缓存查询和收尾，命中与未命中次数见 `counts`。编译额外模块、标签模式重启等不会覆盖前一个单元的时间。
- `assemble` 和 `link` 直接包围外部汇编器和最终链接命令，含进程启动与等待。`phases_ns` 互斥、每行之和等于 `build_ns`。`run_ns` 是正常运行墙钟；`diagnostic_run_ns` 独立记录 `launch`、`runtime_init`、`user`、`exit_wait`，不与前两者相加。

## 额外检查：冷暖缓存产生不同入口代码

同一缓存条件的基线/探针对全部相同，但另做跨迭代检查时，312 组中有 2 组冷暖 ELF 哈希不同：均是 [518_stdlib_b.py 的 wlen](../../tests/run/518_stdlib_b.py#L57) 的 O0，两个入口各一次。两次暖缓存稳定相同。该用例首次 13 个模块未命中，复用时 13 个命中；两种状态都另有一次入口重编。计时报告保留这些原始样本。

用未经插桩的 R98 原生编译器额外复现，正常运行输出相同。保留实际入口 `.s` 后确认，不只是链接元数据变化：冷 16,778 行，暖 16,754 行，首差第 15,919 行，`wlen` 栈帧从 160 到 144 字节，引用计数释放路径也不同。复现的普通输出与保留汇编时的可执行文件逐字节一致。根因未确认；先隔离模块重编后类型信息、标签和引用计数状态，不要先引入跨例常驻进程。

```bash
work=$(mktemp -d)
export PYADAMAS_MODCACHE="$work/cache"
for state in cold warm; do
  build/native/pyadamas build -O0 -o "$work/$state" tests/run/518_stdlib_b.py
  "$work/$state" >"$work/$state.out"
done
sha256sum "$work/cold" "$work/warm"
cmp "$work/cold.out" "$work/warm.out"
```

## 复现样本

每个名字都单独传 `--case`，保持以下顺序；原始证据按 `solo`、`busy`、`stratified`、`heavy` 分档。正反序中每种程序固定使用同一对临时包路径，跨次测量不要求路径相同。分层组是 R98 两档 `seconds` 按程序相加后升序排列，按 40 等份的中点索引取样（从零开始向下取整）；慢集是独立挑选的 R98 O2 最慢六项，另测 O0 以作对照。

- 16 例：`01_basics.py`, `03_functions.py`, `04_containers.py`, `08_regalloc.py`, `11_closure.py`, `14_dict.py`, `22_exception.py`, `40_mro_super.py`, `63_bytes.py`, `122_gen_throw.py`, `190_nonneg_divmod.py`, `231_float_dict.py`, `526_math_pysig.py`, `54_stdlib.py`, `53_json.py`, `83_collections.py`。
- 分层：`contract_typed_ok.py`, `dyn_method_any_container.py`, `139_class_decorator.py`, `522_native_os_time.py`, `del_name.py`, `union_dyn_missing.py`, `func_type_arrow.py`, `102_struct.py`, `empty_container_truth.py`, `213_dylib.py`, `557_datetime_pysig.py`, `asyncio_run_repeat.py`, `os_path_relpath.py`, `optional_numeric_convert.py`, `513_strided_clear.py`, `while_true_return.py`, `fd_wait_invalid_range.py`, `544_typing_accept.py`, `dynattr_getattr_builtin.py`, `itertools_chain_variadic.py`, `except_binds_exception.py`, `callback_mixed_regs.py`, `288_simd_nbody_scalar.py`, `540_glob_accept.py`, `48_branch_mnemonics.py`, `buffer_cinterop.py`, `176_unary_dunder.py`, `155_exc_value.py`, `548_io_accept.py`, `132_dunder_edges.py`, `470_textwrap_opt_semantics.py`, `170_stdlib_textwrap_wrapper.py`, `gc_major_during_del.py`, `252_argparse_help.py`, `173_exc_loop_100k.py`, `unknown_subscript.py`, `251_argparse_errors.py`, `vect_tail_scalar.py`, `selfhost_affix_decode_text.py`, `230_tuple_sort.py`。
- 慢集：`234_re_opt.py`, `403_decimal.py`, `363_tarfile_gz_errors.py`, `271_zipfile_errors.py`, `515_stdlib_a.py`, `518_stdlib_b.py`。
