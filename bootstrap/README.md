# 离线启动与种子更新

正式构建只用 PyAdamas 和 C 工具链。Linux x86-64 用户在仓库根目录运行：

```sh
bash bootstrap/bootstrap.sh
./build/native/pyadamas --version
cmake --build build/native
```

日常开发和本地验收默认只构建当前平台。PR、推送到 master 和手动运行 `native-compiler` 时，CI 分别在 Linux 和 Windows 原生 runner 上验收各自平台。Linux 上如需交叉编译，先安装 MinGW-w64，再显式运行 `cmake --build build/native --target pyadamas_rt_win64`。

Linux x86-64 上交叉编译 Linux AArch64 **标量子集**（需 `aarch64-linux-gnu-gcc`、目标静态 libc、`qemu-aarch64`，安装工具链后重新配置 CMake）：

```sh
cmake -S . -B build/native -G Ninja
cmake --build build/native --target compiler pyadamas_rt_arm64
python3 tools/check_arm64_target.py build/native/pyadamas
build/native/pyadamas run --target=arm64 -O2 example.py
```

`arm64`、`aarch64`、`aarch64-linux` 指向同一目标。可用 `PYADAMAS_ARM64_CC`、`PYADAMAS_ARM64_AS`、`PYADAMAS_ARM64_RT` 指定交叉编译器、汇编器和目标运行库；CMake 可用 `-DPYADAMAS_ARM64_CC=/path/to/compiler`。`asm` 和 `build -c` 无需运行库。`run` 通过 QEMU 用户态执行，不运行虚拟机。

支持整数、布尔、双精度浮点、静态字符串输出、控制流、标量直接调用、递归与可消除的局部元组投影。使用 AAPCS64、16 字节栈对齐和静态 ELF 链接。当前不是 ARM64 原生自举：没有通用堆运行库、类、异常、协程和扩展模块支持；不支持的 IR 会报错，不回退到宿主发射器。

Windows x86-64 用户在仓库根目录运行（需 CMake 3.28+、Ninja、MinGW-w64 GCC、Python 3.10+）：

```powershell
cmake -S . -B build/win -G Ninja -DCMAKE_BUILD_TYPE=Release
cmake --build build/win -j 8
.\build\win\pyadamas.exe --version
python bootstrap/verify_win64.py build/win --cc (Get-Command gcc.exe).Source
python tools/win_smoke.py build/win/pyadamas.exe
```

Windows 固定点验证以当前编译器为 stage1，在新目录逐代生成 stage2、stage3，要求每代 22 个单元零缓存命中、两代对象与 PE 文件摘要完全一致。报告写入 `build/win/bootstrap/win64-fixedpoint.json`。Linux 交叉构建后可显式使用 `--wine`，报告标记为 `wine`。

Linux 交叉验收（安装 MinGW-w64、Wine；如果 GCC 使用模拟 TLS，还需带 Windows GNU 目标的 Clang）：

```sh
cmake -G Ninja -S . -B build/win-cross -DPYADAMAS_TARGET=win64
cmake --build build/win-cross --target compiler
python3 bootstrap/verify_win64.py build/win-cross --wine
python3 tools/win64_corpus.py --compiler build/native/pyadamas \
    --runtime build/win-cross/rt_win64_full.a --work build/win-cross/cases \
    --json build/win-cross/corpus.json
```

语料验收用 Linux 编译器交叉生成 PE，再由 Wine 执行，不等于 Windows 原生 CI。默认逐项运行完整语料，包含 POSIX 专用用例，不跳过差异，存在不一致时退出码非零。可重复传 `--case`。交叉库（zlib、curl、OpenBLAS）可通过 `--cc` 指定的 MinGW 包装器补充头文件和库路径；对应 DLL、Windows Python 和 C 编译器通过 `WINEPATH` 提供。首代编译器使用锁定种子所需的非 TLS 库，后续程序与自举代使用 PE TLS 运行库。

- 默认 [current 锁](seed.lock) 对应 Linux 种子 `seeds/pyadamas-linux-x86_64.xz` 与 Windows 种子 `seeds/pyadamas-win64-x86_64.xz`，保存已验收的最新自举产物。原 [R89 锁](r89.lock) 对应 `seeds/linux-x86_64.xz`，作为规范 IR、汇编和拒绝诊断的历史对照。种子压缩包不再进入仓库，而是按锁文件中的 `seed_url` / `win64_seed_url` 从 [bootstrap-seeds-20261226](https://github.com/Mcd0LUO/PyAdamas/releases/tag/bootstrap-seeds-20261226) 按需下载到本地缓存（Linux `~/.cache/pyadamas/seeds`，Windows `%LOCALAPPDATA%\PyAdamas\seeds`）。
- `build.py` 在私有临时目录解压、逐块核验后才设置可执行权限。下载的压缩包与解压产物都校验 SHA-256，失败即中止。可用 `PYADAMAS_SEED_CACHE` 指定缓存目录、`PYADAMAS_SEED_MIRROR` 指定镜像基址、`PYADAMAS_OFFLINE=1` 禁止联网（缺种子时给出本地路径/缓存诊断）；`-DPYADAMAS_SEED=/absolute/path` 指定的裸二进制或 `.xz` 优先于缓存/下载，且必须符合选中的锁（除非显式传入 `-DPYADAMAS_ALLOW_UNPINNED_SEED=ON`）。哈希保护完整性，不替代对源码树和发布者的信任。
- 显式回退：`PYADAMAS_BUILD_DIR=build/reference-r89 bash bootstrap/bootstrap.sh -DPYADAMAS_SEED_REVISION=R89`。切回默认种子时指定 `-DPYADAMAS_SEED_REVISION=current`；如曾指定自定义种子，另传 `-DPYADAMAS_SEED=` 清空旧路径。构建报告记录版本、提交与实际种子摘要。详见 [R94 交叉验证](../docs/arch/198-r94-seed.md)。
- 默认走**分区自编**：所选原生种子并行编译 22 个独立输入（入口 + 21 个函数单元，唯一常量见 `bootstrap/units.py::DEFAULT_SHARDS`/`UNIT_COUNT`），同时由 C 工具链构建 `rt.o`。入口是全局变量、初始化和虚表的唯一所有者。跨单元按稳定符号链接，布局指纹不一致时构建失败。编译和版本检查成功后才替换正式编译器。
- 生产规划器从[模块契约](interfaces.py)解析核心模块，按[加载依赖](module_graph.py)排序，再用提供方签名生成种子能编译的输入。入口保留共享 ABI；每个工作对象仅归属一个逻辑模块，`objects.json` 的 `module` 字段可查。`python3 bootstrap/test_build.py` 比较反转前端与核心模块发现顺序后的输入、符号和指纹。串行 L5 仍独立保留作参考。
- `PYADAMAS_BOOTSTRAP_JOBS` 是 CMake 变量，控制种子进程并发（0 自动，1–22 手动）；它独立于 `cmake --build ... -j`。机器资源受限时可用 `bash bootstrap/bootstrap.sh -DPYADAMAS_BOOTSTRAP_JOBS=4`。工作队列并发度不会改变分区编号或链接顺序。
- 单体编译可显式设置 `PYADAMAS_CODEGEN_JOBS=4`（默认串行，Linux x86-64，适用 `-O0`），用 `PYADAMAS_CODEGEN_TRACE=1` 确认实际并行。它与 22 单元的 `PYADAMAS_BOOTSTRAP_JOBS` 独立。手工导出编译器单体时给 `tools/selfhost_manifest.py --emit compiler` 加 `--abi-dir` 指向源码所在目录。详见 [R95 使用范围及证明](../docs/arch/199-r95-parallel-codegen.md)。
- 在上述后端进程数基础上，另设 `PYADAMAS_PARALLEL_LOWER=1` 可对符合条件的大型单体并行生成函数和类方法的 IR。两阶段复用同一并发预算，不改变普通程序默认值。详见 [R96 使用与复测记录](../docs/arch/200-r96-parallel-lowering.md)。
- `PYADAMAS_PARALLEL_PARSE=1` 可试用大型单体的并行词法与语法分析；建议先实测，关闭它不会关闭后端和降级。大型完整双链使用 `--integrated-as` 时，单体自编还可分段并行汇编、顺序链接。普通用户程序仍走原汇编器。详见 [R97 测量与限制](../docs/arch/201-r97-parallel-front-assembly.md)。
- `-DPYADAMAS_SERIAL_BOOTSTRAP=ON` 显式选择原有单体 L5 路径，建议在另一个构建目录使用。默认路径不自动回退；这是对照选项，不是损坏缓存的解法。
- 构建目录的 `bootstrap/build.json` 保存产物指纹；`bootstrap/objects.json` 保存本轮对象构建计划、耗时、命中和类布局摘要。无需手工清缓存；在新目录构建才能测量真正的冷启动。详见 [R90 架构与成本](../docs/arch/194-r90-compiler-units.md)。
- `PYADAMAS_BUILD_DIR` 可指定构建目录，`BUILD_JOBS` 控制并发。仓库外运行请用 `cmake --install build/native --prefix /absolute/path`，或设置 `PYADAMAS_STDLIB_DIR` 指向本仓库的 `stdlib/`。
- 改编译器时不要按文件名排序手工拼合。新分片需登记在 `tools/selfhost_manifest.py`，逻辑名到物理路径的映射位于 `tools/compiler_layout.py`。`tools/selfhost_*` 名称保留给现有工具调用者，不是第二份编译器。

## 校验与更新

`bash tools/checkall.sh --dev` 只构建候选和本机运行库。裸命令默认冒烟；开发可用 `--micro` 或 `--case 文件名.py`。合并 `--merge` 只做一次无缓存生产自编，另以冻结候选做 REQUIRED+EXTRA 核心集 O0/O2 双档语料与完整规范对照，不声称已达到固定点。

发布 `--release`（等价 `--merge --full --both`）强制两条独立冷链；单链排查用 `--fixedpoint` 或 `--fixedpoint --units`。分片顺序检查需要 Git 历史。详见 [分级和计时](../docs/arch/202-r98-native-gates.md) 和 [原生验收](../docs/testing.md)。

短程序计时独立于门禁。`python3 bootstrap/profile_short.py --prepare --probe build/phase-probe --entry --json build/phase-first.json` 构建隔离探针，默认对微验六例做双档双入口配对。见 [R99 测量口径](../docs/arch/203-r99-short-profile.md)。

可选 `-DPYADAMAS_COMPACT_RT=ON` 在 GNU ld 下预合并运行库只读节，默认保留逐函数布局。`pyadamas build-batch` 支持按行接收制表符分隔的 `-O0`、`-O2` 或 `-O3`、源文件和输出路径，逐条返回状态码。`-O3` 为独立档位：在 `-O2` 原管线 `inline` 后紧接一个 `escape`（默认 33 遍），不改变 `-O2` 调度。详见 [R100 使用与测量](../docs/arch/204-r100-batch-link.md)。

`PYADAMAS_LINKER=lld` 仅为用户程序的最终链接选择 PATH 中的 `ld.lld`，默认不启用。双档验证用 `--linker lld`。文件路径用 `python3 tools/selfhost_manifest.py --group opt` 等命令查看；[R101](../docs/arch/205-r101-loop-link-layout.md) 说明了命名映射和异常表兼容约束。

合并档（至少 12 槽）在本机目标构建后并发完成剩余默认目标。O0/O2 默认通过 `--resident` 复用隔离的 build-batch 编译父进程，`--no-resident` 可改为独立启动；可选 `--linker lld --link-plan` 通过 ELF 对照的链接参数提速。二者都不复用程序结果；发布档仍用独立启动。见 [R102](../docs/arch/206-r102-merge-architecture.md)。

要升级种子，先用现有种子构建候选并保留版本和指纹，跑双档独立语料和三代固定点，再单独评审；把新压缩包上传为新的 `bootstrap-seeds-<日期>` GitHub Release 资产（旧的 seed release 保持不可变），再更新锁文件中的 `seed_file`、`seed_sha256`、`seed_url`（以及 `win64_*` / R89 对应字段）；不得把未验证的输出自动提升成下一轮种子。旧种子和源码分别保存在 `bootstrap-r89` 和 `selfhost-r89` 标签。没有现成 Linux 种子的平台仍需先移植引导程序。

## 已知瓶颈与高难度 TODO

以下工作涉及跨模块契约与 ABI 改动，作为后续独立优化方向保留：

- **D（直出目标文件 / 单元路径 `--integrated-as` 化）**：当前 `parallel.Build.compile` 先由种子生成 `.s`，再经 `bootstrap/objects.py` 重写 `.LfN` 符号别名并调用外部汇编器生成 `.o`；后续可评估由后端/汇编适配器直接产出 COFF/ELF `.o` 或为分区单元接入集成汇编（参考上文 `--integrated-as` 约束），省去全量 `.s` 落地、正则改写与二次进程启动开销，同时保留 `objects.split` / `debug_table` / `.LfN` 按名绑定契约。
- **E（共享声明与接口摘要二进制缓存）**：当前 `bootstrap/units.py` 的 `plan()` 会为每个单元（共 `0..18` 个单元）拼装完整共享类声明、全局槽位与函数签名桩文本，导致各并发种子进程重复词法分析、语法分析与类型检查同一套大型前置接口；后续可探索只规划一次类型/类布局镜像并在单元进程间复用接口快照（需严格保持确定性与 `objects.validate_objects` 的布局校验）。
- **F（突破 19 单元上限与 Windows 规划缓存，已落地）**：单元数已从 19（`RANGE 0 18`）扩至 22（`bootstrap/units.py::DEFAULT_SHARDS = 21`，`CMakeLists.txt` 同步 `RANGE 0 21`），模块内改用确定性 LPT 均衡装箱（`lower` 分 8 片），并在 `units.py` 清空直接嵌套函数体及缓存 `module_graph.parse`（`units-v2`）。25 单元及以上因共享声明重复与 `u00/entry` 固定开销不再继续提速；如需进一步突破，需配合上文 **E** 或跨进程冷解析池。
