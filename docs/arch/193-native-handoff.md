# R89：原生编译器交接与开发成本

**结论：C++ 实现已归档。** `src/` 现在是 PyAdamas 自身实现的编译器。日常工作不再要求构建第二套编译器；改动编译器源码后的重建时间没有明显缩短。

## 恢复点

| 本地 Git 引用 | 提交 | 用途 |
| --- | --- | --- |
| `archive/cpp-compiler`、`cpp-final` | `99d86d86434a` | 旧 C++ 实现及原构建、测试工具 |
| `selfhost-r89` | `1b65de5b4b01` | 交接前 [791 项验收](192-r89-full-native.md) 的自举源码 |
| `bootstrap-r89` | `dd4038a83916` | 上述源码和离线种子、校验锁 |
| `migration/native-r89` | 本次交接 | 新源码与正常构建入口 |

要使用旧版本，请在**独立目录**运行 `git worktree add --detach ../pyadamas-cpp cpp-final`。旧版使用 CMake、Ninja 和 C++23 工具链；`cmake -S ../pyadamas-cpp -B ../pyadamas-cpp/build/rel -G Ninja -DCMAKE_BUILD_TYPE=Release` 后用 `cmake --build ../pyadamas-cpp/build/rel -j8`。无需在有暂存改动的工作区切换分支。上述引用均为本地引用，没有自动推送。

## 启动与检查

```bash
bash bootstrap/bootstrap.sh
export PATH="$PWD/build/native:$PATH"
pyadamas check tests/run/122_gen_throw.py
pyadamas run -O0 tests/run/122_gen_throw.py
cmake --build build/native
CHECKALL_FIXEDPOINT_FRESH=1 bash tools/checkall.sh --merge --jobs 12
```

- `src/` 按 frontend、typecheck、ir、lower、opt、backend、driver 分区。138 份源码内容与交接前逐字节一致，保持显式拼合顺序。`tests/compiler/` 的 668 个文件与迁移前夹具的 Git 树哈希完全相同；运行时、标准库、791 个运行程序和期望未改。
- 构建使用 C11 运行时、Python 拼合工具及 [已锁定的原生种子](../../bootstrap/README.md)。主构建只启用 C；不需要 C++ 编译器、C++ 源码或联网获取种子。保留 C 工具链、binutils、glibc 等宿主依赖。
- `cpp-final` 和 `selfhost-r89` 是历史开发与对拍的恢复点。原驱动的诊断类命令和包管理选项并未全部移植；现支持 `build`、`run`、`check`、`asm`、`deps` 及 `-O0`、`-O2`。不把旧 T0–T5、PCH、Windows、包管理及历史专用脚本视为本轮验证通过。旧环境的 `build/selfhost-switch/env` 不再是主线入口。
- `tools/checkall.sh` 是原生验收入口。`--merge` 运行全量而非按 C++ 文件类型选择 T0–T5；`--quick` 只测核心子集，`--light` 不跑固定点。`tools/bootstrap_fixedpoint2.sh` 保留 `--stage0` 这一参数名，但这里传入的就是构建出的原生编译器。

## 验收证据

| 检查 | 实测结果 |
| --- | --- |
| 空目录最小构建（无旧源码、无原仓库 Git 历史、无编译器产物） | 配置 0.73 s，构建 123.35 s，拼合结果和迁移前逐字节一致 |
| `-O0` 与 `-O2` | 各自原生与无回退独立包装器均为 791/791；另各 10 个探针通过 |
| 固定参考种子 → 正式编译器 | 572 份 canonical IR、汇编逐字节一致 |
| 低层入口 / I/O / 负例 | 36 + 10 个程序与 CPython 返回码及输出相同；26 + 3 个负例拒绝且无输出残留 |
| CTest / 拼合缓存 / 种子 | 4 / 7 / 2 项通过；训练引用与缓存另跑 34 项通过（有重叠） |
| 无缓存固定点 | P1=P2、stage2=stage3、行为 16/16、独立检查通过 |
| `--merge` 新目录冷跑 | 578.40 s，退出码 0；包含构建、完整程序验证和冷自举 |

运行语料以用例的原始期望为准，按文件头启用语言开关。规范对拍使用固定的 R89 种子而不是正在构建的编译器自己；本轮没有使用归档 C++ 参考驱动替新编译器处理拒编。100% 只描述 791 项语料。固定点基于相同绝对源路径；不同目录存在路径常量，不承诺跨路径生成相同二进制。

- R89 启动种子 SHA-256：`74dc8fb5b976f0df9d791a9a78f2cf1dfb9c9ed99bbeb2037e8c96d3099c5d04`
- 迁移前后 L5 SHA-256：`373fb39a174a3958b35abb9cae8e2f9a2b0416850c869f7a6a2a0caf57811653`
- 本次默认构建 `build/native/pyadamas` SHA-256：`180ee8f063bff22acf25512c879906069bc8b4028c624f13d1e054c0060d7b0c`
- 工作区证据：`build/native/{coverage-0,coverage-2,fixedpoint}.json`。

## 开发等待成本

同一台 Linux x86-64 主机，48 逻辑核，Python 3.14.4、CMake 4.2.3、Ninja。使用 `tests/run/122_gen_throw.py`，测量进程启动至退出的墙钟时间，`-O0` 每次写同一个输出路径，包含汇编及链接。每项预热一次后 7 次取中位数。原生前后是同一份 R89 编译器语义；旧 C++ 为原工作区 `build/lead/pyadamas`，可能命中其缓存，不代表纯代码生成速度。

| 工作 | 原 C++ | 搬迁前 R89 | 搬迁后原生 |
| --- | ---: | ---: | ---: |
| 小程序 `check` | 5.38 ms | 74.30 ms | 72.04 ms |
| 小程序 `build -O0` | 8.06 ms | 194.83 ms | 192.25 ms |
| 编译器主体自编（不含拼合，单次） | — | 96.93 s | 97.35 s |

- 无改动执行 `cmake --build <build> --target pyadamas`：约 54 ms。无需每次重新拼合或编译。
- 实际改动：在隔离副本把 CLI 帮助中的空格改一处，增量重建后核实新帮助输出。总计 **113.98 s**，其中准备与拼合 15.56 s、编译约 98.09 s。未改动正式源码。
- 迁移前仅热拼合为 2.48 s（3 次中位数）；它不包含编译器重建，不能与空构建混为一谈。第一次从零 CMake 构建 119.94 s，另有配置 0.91 s。
- 小程序前后差异约 1–3%，单次编译器自编差异不到 1%，不应解读为可靠提速。相对旧 C++ 热路径，小程序检查和构建仍明显更慢。实测期间存在并行检查，长任务是单次观测，不是隔离 CPU 的性能承诺。
- 主要瓶颈仍然是 L5 单编译单元。只改应用时请直接用现成编译器；改编译器后才需重建。下一步应量化组织方式、模块级缓存与驱动启动的收益，而非继续改目录名。
