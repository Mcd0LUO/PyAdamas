# 96 — R42 stdlibpath：stage0 的 `.pysig` 查找去掉 cwd 依赖（修 R38b 回归）

> 一句话：`src/cimport/native_sigs_parse.cpp` 的 `sigs_dir()` 在 `PYADAMAS_STDLIB_DIR` 宏缺失时回退到相对路径
> `"stdlib"`；R38b 把该宏收进生成 TU 后，sigs 查找实际变成 `<cwd>/stdlib/sigs`。本轮删掉回退，改调
> `pyadamas::stdlib_dir()`（与模块表/导入解析同源的绝对定位）：从任意 cwd 调用 stage0 行为一致、产物逐字节不变。

## 0. 结论

| 项 | 结果 |
|---|---|
| 复现（修前） | `cd /tmp && pyadamas build` 编译 `import time; t: float = time.perf_counter()` → `error: module 'time' has no attribute 'perf_counter'`；同一文件 `cd <repo>` 成功 |
| 修后 | 从 `/tmp`、`/`、仓库根三处编译/运行成功；stdout 与 CPython 3.14 **逐字节相同** |
| cwd 不再参与 | cwd 下放**全量旧 `stdlib/sigs`** 副本（把 `time.perf_counter` 改成 `-> int`）：修前 `asm -O2` 静默变化（多一条 `cvtsi2sdq`），修后与干净树逐字节相同 |
| 产物不变 | 12 基准 `asm -O2` 修前/修后 **12/12 逐字节一致**（§4.4 哈希）；带原生模块的程序 `asm` 与修前「repo cwd」一致 |
| 闸门 | 全量 difftest **738/0**；full 闸门（suite 全量 / bench-12x4 / win64 / mn / cache_key / check_size / 自举 / net / pin）见 §4.6 |
| 改动面 | `src/cimport/native_sigs_parse.cpp` 1 文件（+14/−6） |

## 1. 根因

`src/cimport/native_sigs_parse.cpp`（R39 从 `native_sigs.cpp` 拆出的解析 TU）里原来是：

```cpp
// 独立自测（单独编译本文件）时没有 CMake 的宏。
#ifndef PYADAMAS_STDLIB_DIR
#define PYADAMAS_STDLIB_DIR "stdlib"
#endif
// ...
inline std::filesystem::path sigs_dir() {
    return std::filesystem::path(PYADAMAS_STDLIB_DIR) / "sigs";
}
```

R38b 的路径宏局部化（`eee532bf`）把 `PYADAMAS_STDLIB_DIR` 从每个 TU 的 `-D` 收进唯一生成 TU
（`cmake/pyadamas_build_config.cpp.in` → `build_config::stdlib_dir()`；`CMakeLists.txt:342,646`），
于是这个 `#ifndef` 在正常构建里**必然成立**：`sigs_dir()` 解析成相对路径 `<cwd>/stdlib/sigs`。
R38b 同日的热 TU 瘦身（`7b1c600a`）把 header inline 实现搬进 `native_sigs.cpp` 时原样带上了这段回退，
R39 拆 TU（`4452aebe`）又原样搬到 `native_sigs_parse.cpp` —— 回退一直活到 R41（`docs/arch/95-r41-results.md`
§3 记为「附带发现，待 lead 修」）。

影响（R41 实测 + 本轮复验）：

- 从仓库外 cwd 调用 stage0（`build`/`asm`）→ `.pysig` 找不到 → 原生模块成员全缺，fail-closed 报
  `module 'time' has no attribute 'perf_counter'`（不是静默错值，但 fixed-point harness / CI 会莫名失败）；
- cwd 里恰好有**旧/改过的** `stdlib/sigs` → 签名静默生效，**类型检查与产物被 cwd 改变**（§4.3 实测）；
- `check` 模式在 cwd 无 sigs 时走「签名缺失 → unknown 放行」的路径，检查强度也随 cwd 变。

## 2. 修法

`sigs_dir()` 改为与模块表/导入解析**同源**的 `pyadamas::stdlib_dir()`：

```cpp
inline std::filesystem::path sigs_dir() {
    return std::filesystem::path(pyadamas::stdlib_dir()) / "sigs";
}
```

`pyadamas::stdlib_dir()`（`src/driver/util.cpp:249`）的解析顺序：`PYADAMAS_STDLIB` 环境变量 → 编译期路径 →
可执行文件旁的发布布局（`<exe>/stdlib`、`<exe>/../stdlib`、`<exe>/../share/pyadamas/stdlib`）。
`driver/modules.cpp` 的模块表、`build`/`check` 的 include_dirs 用的都是它。

**为什么不用 `build_config::stdlib_dir()`（R41 文档里的建议值）**：

1. 它只覆盖「编译期绝对路径」这一层，跳过 `PYADAMAS_STDLIB` 覆盖与可执行文件旁的回退。发布二进制被拷到
   没有本仓库的机器上运行时，模块表按 `<exe>/../share/pyadamas/stdlib` 解析、sigs 却按开发机烧死的
   `/src/.../stdlib` 解析 → 原生模块签名全缺 = **换一种形态的同一个 bug**。
2. `driver/modules.cpp` 的 `path_under_sigs_dir()`（sigs 目录被误 import 的防护）用的是 `pyadamas::stdlib_dir()`；
   两处根不同会在 `PYADAMAS_STDLIB` 场景下互相打架。
3. `docs/module-hole-abi.md` 的 stdlib 副本实验按 `PYADAMAS_STDLIB=<copy>/stdlib` 切实现，sigs 必须跟着切。

**分层说明（唯一需要 reviewer 留意的点）**：本 TU 因此 `#include "driver/util.h"`。这是 **.cpp 级依赖**，
不进任何头文件链（`cimport/native_sigs.h` 仍只含模型头，typecheck/lower 的 include 面不变）；
`tools/check_layers.sh` 无 cimport→driver 规则，既有先例 `src/ir/deps_json.cpp → driver/modules.h`。
若将来收紧分层，正确做法是把 `stdlib_dir()` 实现下沉到 `common/`（本轮为最小改动不做，见 §5）。

**为什么不加「sigs 目录缺失」硬错误**：`.pysig` 按模块可选（没有声明文件的模块合法地退回硬编码口径），
`load()` 的接口契约就是「没有文件返回 nullptr」；硬错误会打断 `PYADAMAS_STDLIB` 指到只含 `.py` 的副本等既有流程。
修后根目录与模块表同源——根错了模块解析会先报明确错误，不会再出现「模块找得到、签名找不到」的分裂状态。

## 3. 改动

`src/cimport/native_sigs_parse.cpp`（+14/−6）：

- 删 `#ifndef PYADAMAS_STDLIB_DIR → #define "stdlib"` 回退；
- 加 `#include "driver/util.h"`；
- `sigs_dir()` 改 `pyadamas::stdlib_dir() / "sigs"`，注释写清 R38b 回归与「绝不回退到 cwd（fail-closed）」；
- 文件头补一行 R42 说明。

「独立自测（单独编译本文件）」：`-c` 单文件编译不变（`driver/util.h` 只有声明）；要**链接**成可执行需要一个
`stdlib_dir()` 定义（与模块表同源，本来就需要 driver）。仓库内没有单独链接本文件的工具（已 grep `tools/`、`tests/`、`selfhost/`）。

## 4. 验证

### 4.1 复现与修复（同一程序，同一源码路径）

```bash
# /tmp/t.py: import time / t: float = time.perf_counter() / print(t > 0.0)
cd /tmp && pyadamas build -O1 -o t_from_tmp t.py        # 修前：exit 1
#   /tmp/t.py:2:29: error: module 'time' has no attribute 'perf_counter'
cd <repo> && pyadamas build -O1 -o /tmp/t_from_root /tmp/t.py   # 修前：exit 0（cwd 有 stdlib/sigs）
cd /tmp && pyadamas asm -O2 sigprog.py                  # 修前：exit 1（time/math/re 的成员全缺）
```

修后：三种 cwd 全部 exit 0。`sigprog.py` 为覆盖多原生模块的探针（`time.perf_counter`/`math.sqrt`+`fabs`/
`os.path.join`/`random.seed`+`randrange`/`re.compile`+`match`/`collections.deque`/`time.localtime`）。

### 4.2 原生模块正确性（cwd = /tmp，对 CPython 3.14）

`/tmp/m.py` 用 `perf_counter`、`math.sqrt`、`math.fabs`、`os.path.join`、`random.seed/randrange`、
`re.match(...).group(1)`、`time.localtime(0.0).tm_year`、`sys.argv`：`pyadamas build -O2` 从 `/tmp` 编译运行，
stdout 与 CPython **逐字节相同**（`diff` 空）。

> 注：`len(deque)`、`datetime.date` 的属性访问（`.year`）在本基线就是未建模的（与 cwd 无关、修前修后都一样），
> 不是本轮改动引入的；因此探针里不含这两项。

### 4.3 cwd 不再参与（产物级证据）

构造 `/tmp/poison/stdlib/sigs` = **全量** `stdlib/sigs` 副本，只把 `time.pysig` 的 `perf_counter() -> float`
改成 `-> int`；从该 cwd 对同一 `sigprog.py` 出 `asm -O2`：

| 场景 | 修前二进制 | 修后二进制 |
|---|---|---|
| cwd = 仓库根（干净 sigs） | 基线 asm（1357 行） | 与修前逐字节相同 |
| cwd = `/tmp/poison`（改过的 sigs） | **asm 变化**（1360 行，`perf_counter` 调用点多出 `cvtsi2sdq` 强转）——cwd 静默改变了产物 | 与干净树**逐字节相同**（poison 被忽略） |
| cwd = `/tmp`（无 `stdlib/`） | 编译失败（成员全缺） | 编译成功且 asm 与干净树**逐字节相同** |

### 4.4 12 基准 `asm -O2` 逐字节不变

`bench/compare/` 的 12 个基准，修前/修后两个二进制各出一次 `asm -O2`（同一源码绝对路径、同一 cwd=仓库根），`cmp` 全部相同：

| 基准 | sha256（修后，前 12 位） |
|---|---|
| binary_trees | `bad92f62c0b1` |
| collatz | `67d06c4fc162` |
| fannkuch | `61be02b26f0e` |
| fasta | `7253f564415f` |
| fib | `389a6b0596d1` |
| mandelbrot | `5eb95bd41bdc` |
| matmul | `ee4a2b003be0` |
| nbody | `e26ebf23ad82` |
| nqueens | `8dd6abe5787f` |
| sieve | `c1750c4e0f92` |
| spectral_norm | `b7888ca35274` |
| wordfreq | `26001bc0cac5` |

另：带原生模块的 `sigprog.py` 的 `asm -O2`，修前（cwd=仓库根，唯一能工作的路径）与修后（cwd=/tmp）**逐字节相同**
（1357 行）——证明修后解析到的签名内容与旧口径一致，只是不再依赖 cwd。

### 4.5 全量 difftest

`PYADAMAS_TEST_JOBS=16 bash tools/difftest.sh <bin>`：**738 个用例，0 个不一致**。

### 4.6 full 闸门（`tools/checkall.sh --merge --full --base 0ffbc147`，T5）

口径：`PYADAMAS_BIN=<私有 build>/pyadamas CHECKALL_SKIP_BUILD=1 SUITE_BUILD_DIR=<私有套件目录>`
`PYADAMAS_TEST_JOBS=16 bash tools/checkall.sh --merge --full --base 0ffbc147`（`--no-build`：编译器先在私有
build 目录增量构建，**不碰** lead 的 `build/lead`；本机 perf 不可用 → avx512/vect/perf-baseline 记 SKIP）：

| 闸门 | 状态 | 备注 |
|---|---|---|
| suite（全量） | PASS | **808 ran ok / 0 失败** |
| difftest（全量） | PASS | **738 个用例 / 0 个不一致** |
| check_size | PASS | 含分层依赖 + docs 链接 + 文件规模 |
| binary_size / win64_target / mn_skeleton | PASS | win64：asm 8 + `build -c` 3（COFF）+ 链接 PE32+ + wine 实跑 12 例输出逐字节一致 |
| netbench | PASS | A/B M=1,4,8 ×7 + 缩放 10% + 稳定性 ×10（120/120） |
| 自举 5 项 | PASS | ast 734/734、check 872/872、canonical 334/334（IR 334/334）、e2e 36/36+负例 25/25、io e2e 10/10 |
| cache_key / bench-12x4 | PASS | bench-12x4 **48/48 逐字节一致** |
| git-status | PASS | 0 项变更 |
| avx512_vect / vect-variants / perf-baseline | SKIP | 本机 perf 不可用（与改动无关） |
| pin-realistic | PASS | pa vs Go pin-min |

**结果：全部通过**（TOTAL 10:07.86；改动面 1 个文件 = `src/cimport/native_sigs_parse.cpp`——本次闸门跑在
commit 之前的 src 改动上，文档改动随提交落盘，docs 链接由 `tests/check_size.sh` 单独复跑验证）。

### 4.7 审计：`src/` 里还有没有同类 cwd 回退

- `grep -rn '"stdlib"' src/`：只有本处（已删）。其余 stdlib 路径全部走 `pyadamas::stdlib_dir()`（绝对路径）：
  `driver/modules.cpp`（模块表/`path_under_sigs_dir`）、`driver/build.cpp:337`、`driver/check.cpp:326,401`、
  `driver/program_opts.cpp:67`、`main.cpp:131`。
- `src/driver/link.cpp` 的 `PYADAMAS_AS/LD_EXECUTABLE`、`LD_FLAGS`、`LD_TAIL` 4 个宏仍是 `-D`（R38b 只收敛了 7 个
  路径宏），但值是系统路径或空串；空串回退 `cc`/`as` 走 PATH，**不是 cwd**，且值不随 worktree 变（ccache 无影响）。
- `src/cimport/cimport.cpp:321-323` 的 `std::filesystem::current_path()` 是 `.cpya` 用户文件的搜索根
  （importer 目录 → `-I` → cwd），属**有意的**用户搜索路径语义，不在本轮范围；只有程序用了 `cimport` 且文件
  只存在于 cwd 时才有 cwd 依赖。
- `main.cpp:334`（相对输出路径）、`manifest.cpp:464,469`（找项目根）的 cwd 使用都是正常语义，不是路径回退。

## 5. 负结论 / 风险 / 未验证

1. **负结论①**：不用 `build_config::stdlib_dir()`（只覆盖编译期路径一层，理由见 §2）；
2. **负结论②**：不保留任何形式的相对回退（包括「只在环境变量显式要求时」）——relative 回退的语义就是 cwd，
   没有安全的启用条件；
3. **风险**：`cimport/native_sigs_parse.cpp → driver/util.h` 的 .cpp 级分层例外（§2）。若 lead 不接受，可一行改成
   `build_config::stdlib_dir()`，代价是放弃 env 覆盖与发布布局两种回退的一致性；
4. **未验证**：Windows 路径；`PYADAMAS_STDLIB` 指向**不含** `sigs/` 的副本（此时原生模块按修前「repo cwd 下同样
   情形」退回硬编码口径，行为未变）；跨机器发布布局（`<exe>/../share/pyadamas/stdlib`）只做了代码路径审读，未实机验证；
5. **不做**：`tools/bootstrap_fixedpoint*.sh` 的 cwd 隔离（R41 建议项）——修后不再需要，故不改。

## 6. 复现 / 回归命令

```bash
# 1) cwd 依赖复现（修前必失败、修后成功）
cd /tmp && printf 'import time\nt: float = time.perf_counter()\nprint(t > 0.0)\n' > t.py
"$PYADAMAS" build -O1 -o t t.py       # 修前：error: module 'time' has no attribute 'perf_counter'

# 2) 产物不变（12 基准）
for n in binary_trees collatz fannkuch fasta fib mandelbrot matmul nbody nqueens sieve spectral_norm wordfreq; do
"$PYADAMAS" asm -O2 bench/compare/$n.py | sha256sum; done

# 3) 闸门
PYADAMAS_BIN="$PYADAMAS" CHECKALL_SKIP_BUILD=1 bash tools/checkall.sh --merge --full --base 0ffbc147
```
