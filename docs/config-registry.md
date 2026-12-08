# 编译器侧配置注册表（P1-2 前半）

把 `src/` 里散落的 `PYADAMAS_*` 环境变量收敛成一张可校验的注册表：

- **单一事实源**：[`tools/config_registry.def`](../tools/config_registry.def)
- **派生清单**：[`tools/gen_config_registry.py`](../tools/gen_config_registry.py)（JSON / C++ 头）
- **一致性校验**：[`tools/check_config_registry.py`](../tools/check_config_registry.py)

本轮只建表、生成、校验，**不接线到编译器**（不改 `main.cpp` / `build_cache.cpp`）。

## 口径

对基线 `8344415b` 实测：`src/` 里共出现 **91 个**不同的 `PYADAMAS_*` 标识符，
其中真正被读取的只有 **69 个**（64 个 `std::getenv("…")` + 5 个经
`gate()` / `env_limit()` 间接读取），其余 22 个是：

| 类别 | 个数 | 说明 |
|---|---|---|
| `macro` | 15 | CMake `-D` 编译期宏（`RT_OBJ`、`STDLIB_DIR`、`LD_*` 等） |
| `runtime-env` | 3 | 由 `runtime/*.c` 读取（`EXC_TRACE`、`GC_DISABLE`、`GC_INCR_MARK`） |
| `test-harness` | 1 | `TEST_ASAN`，`tests/run_tests.sh` 读，编译器不读 |
| `stale` | 3 | 无读取点，仅注释/缓存键残留（`GRELDBG`、`RA_LIVENESS_STATS`、`ZERO_COST_EXC`） |

`runtime/` 里还有一批运行期开关（`GC_THREAD`、`GC_STRATEGY`、`VT_M` 等），
不在本表范围；同一条款可由 P1-2 后半以同样的 .def 机制补一张运行期表。

## .def 列

`name | kind | category | default | codegen | cache | doc | purpose`

- `kind`：`env` / `macro` / `runtime-env` / `test-harness` / `stale`（见上表）。
- `category`：
  - `stable`：已结账、行为稳定（含默认开）；
  - `experimental`：实验/opt-in，可能被删或默认值会变；
  - `diagnostic`：只影响 stderr 输出/校验，不改变正常产物语义。
- `default`：不设变量时的行为（`off` / `on` / `auto` / 数值 / 路径 / `未设`）。
- `codegen`：`1` = 会改变生成的 asm/目标文件。
- `cache`：`codegen=1` 时如何进入缓存身份——
  - `key`：名字必须出现在 `src/driver/build_cache.cpp` 的缓存键代码里；
  - `manifest`：经 manifest 字段校验（当前无条目使用）；
  - `gap`：影响 codegen 但缓存键未覆盖，已知缺口，默认只告警；
  - `codegen=0` 一律写 `n-a`。

## 已知缓存缺口（`cache=gap`，3 条）

| 开关 | 证据 | 风险 |
|---|---|---|
| `PYADAMAS_ALIGN_CHECK` | `src/backend/block.cpp:365` 给每个函数入口发 `movq/andl/cmpl/je/ud2` 自检 | 用它编译写入 modcache 后，普通 build 可能命中带 `ud2` 的产物 |
| `PYADAMAS_FORCE_UNKNOWN_INDEX` | `src/driver/build.cpp:756` 强制 `needs_unknown_index=true` | manifest 的 `unknown_index` 只写不比较；普通 build → 再设 FORCE 会命中旧产物、开关被静默忽略（A/B 数据失真，产物方向安全） |
| `PYADAMAS_CDECL_CPP` | `src/cimport/cdecl.cpp:59` 选择预处理 C 编译器 | 展开结果驱动 cimport 绑定生成，换编译器不使 modcache 失效 |

这三条都不在本次改动允许的范围内（`build_cache.cpp` 接线由 lead 决定），
所以注册表先如实标 `gap`；`--strict` 会判红，修完清零后建议在闸门里启用。

## 加一个新开关

1. 在代码里读 `getenv`（或 `gate`/`env_limit`）；
2. 在 `tools/config_registry.def` 追加一行（8 列，名字必须唯一）；
3. 若 `codegen=1`，同步把名字加进 `src/driver/build_cache.cpp` 的缓存键；做不到就写
   `cache=gap` 并在 PR/报告里说明；
4. 跑 `python3 tools/check_config_registry.py`（默认树必须绿）；
5. 已删除的开关保留 `kind=env` + 报错路径，或标 `stale` 待清理。

## 命令

```bash
python3 tools/gen_config_registry.py --check                    # 只校验 .def（91 条）
python3 tools/gen_config_registry.py > /tmp/registry.json       # JSON 清单
python3 tools/gen_config_registry.py --format header --output /tmp/config_registry.h
python3 tools/check_config_registry.py                         # 默认：gap 只 WARN，退出 0
python3 tools/check_config_registry.py --strict                # gap 也判红（当前 3 条）
python3 tools/check_config_registry.py --selftest              # 注入缺失项/漏键项，断言退出 1
```

## 局限

- 变量形式的 `std::getenv(name)`（`src/driver/build_cache.cpp` 的 `env_limit` 内部）
  无法静态关联；调用点的字面量已按名字覆盖。
- 注释里出现的 `PYADAMAS_*` 也要求登记，否则文档引用的旧名字会悄悄漂移
  （当前 `GRELDBG` / `RA_LIVENESS_STATS` 就是这么发现的）。
