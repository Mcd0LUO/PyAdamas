# 变更记录

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。自 `0.953.0` 起采用 [Semantic Versioning 2.0.0](https://semver.org/zh-CN/)：`MAJOR.MINOR.PATCH`，发布标签为 `vX.Y.Z`。`0.x` 阶段公开接口尚未冻结：新增能力或不兼容调整提升 MINOR，向后兼容的修复提升 PATCH；`1.0.0` 表示首个稳定公开接口。历史 `0.952` 及更早的次版本号保留原样，不重写。

早期阶段没有逐条留痕，按阶段归纳；0.4 之后逐条记录。

> **历史归档**：0.800–0.952 的逐版本记录已移到 [docs/archive/changelog-0.800-0.952.md](docs/archive/changelog-0.800-0.952.md)；
> 0.450–0.799 见 [docs/archive/changelog-0.450-0.799.md](docs/archive/changelog-0.450-0.799.md)（更早版本见 [docs/archive/](docs/archive/README.md)）。本文件只保留 0.953 及以后。

<!-- 0.559–0.632 的条目在 2026-11-26 的一次文件回退中丢失，未恢复；逐条记录见归档历史中的 `git log --oneline 0.559..0.632` 与 `docs/refactor-plan.md`。 -->

## [0.953.5.20261226] - 2026-12-26

- **引导种子外置**：`bootstrap/seeds/` 三个压缩包（current Linux/Win64 与 R89）移出仓库，改由 GitHub Release `bootstrap-seeds-20261226` 托管；`seed.lock` / `r89.lock` 增加 `seed_url` / `win64_seed_url`，`bootstrap/build.py` 按需下载到用户缓存（`PYADAMAS_SEED_CACHE` 可覆盖），下载与解压均校验锁文件 SHA-256，支持 `PYADAMAS_OFFLINE=1`、`PYADAMAS_SEED_MIRROR` 与既有 `-DPYADAMAS_SEED` 本地覆盖。
- **R89 处理**：仓库内 R89 种子文件已删除；保留 `r89.lock` 的 URL 与 SHA-256，规范/拒绝 oracle 仅在运行时按需下载 R89 作为历史对照。
- **CI/发布**：Linux/Windows/交叉验收与 release 工作流增加种子缓存；`0.953.4.20261226` 发布已同时提供 Linux tar.gz 与 Windows x86_64 zip 资产。

## [0.953.4.20261226] - 2026-12-26

> 本版使用带日期后缀的版本号 `0.953.4.20261226`。

- **调用与协程**：模块级协程/异步生成器与同步生成器统一支持 `*args`/`**kwargs`/keyword-only/默认参数；修复带 `*args` 展开调用时前导固定实参类型推断丢失；新增 `tests/run/coroutine_param_forms.py` 覆盖结果、异常类型、执行顺序、后台任务清理与事件循环连续启动。
- **语义缺口与容器边界**：补齐静态 `dict[str,float]`/`dict[int,float]` 标记与静态 `list[str]` 永生字面量识别；修复 `Optional[float]` 的 `is None`/参数打印在 O2 下的汇编与寄存器搬运问题；新增 `optional_bool_float_counterexample.py`、`dynamic_guard_static_str_literals.py` 与跨模块容器布局回归；裸容器注解初始化、默认哨兵 `None` 与全局赋 `None` 不再误触发容器守卫。
- **CI 与发布**：同步 CLI 默认 `-O2` 的引导单测；release 工作流新增 Windows x86_64 构建、CTest、smoke 与 `pyadamas-*-windows-x86_64.zip` 发布资产（`tools/make_release_win.py`）。

## [0.953.3.20261226] - 2026-12-26

> 本版使用带日期后缀的版本号 `0.953.3.20261226`。

- **包管理 P0**：新增 `pyadamas.toml` 清单与确定性 `pyadamas.lock` 锁文件，支持 path 依赖、git tag/rev 精确依赖、`resolve` / `fetch` / `gc` 命令、`--locked` 锁校验以及 `ModuleMap` 编译消费；CLI 帮助与 usage 同步改为子命令式。
- **容器边界检查**：静态具体容器与可变动态容器共享存储改为编译期拒绝；动态 list/dict 进入静态参数、返回值、`extend`、切片赋值和字典解包前增加运行期逐元素/逐键校验，失败在写入前抛 `TypeError` 且原对象不变；新增 `tests/run/container_boundary_equiv.py` 与跨模块回归，说明见 `docs/container-boundary.md`。
- **编译器问题（pya-dogfood）**：修复 11–16、18–20、22、23（模块成员表与重导出类构造、循环导入构建期拒绝、int/float 多返回分支与声明槽 ABI、ifexp 空洞、`*args` 转发及 slice、`type()`、`@`/`__matmul__` 语法缺口、`slice` 对象字段改用 Optional[int]（省略字段为 `None`）、`int | None` 改用永生 `pa_dyn_none()` 单例盒区分 None 与 0、负 quiet NaN 进 list 与 `struct.pack("<d", nan)` 低字节偏差）；另修复混合返回中固定 `tuple` 标量元素按 unknown 域装箱、用户绑定遮蔽同名内建调用（`abs`/`round`/`len`/`str`/`max`/`sum`/`issubclass` 等）、函数值形参签名刷新与局部函数值优先（新增 `tests/run/mixed_return_tuple_unknown.py`、`builtin_name_shadowing.py`、`function_value_param.py`）；`Optional[bool]`/`Optional[float]` 维持原哨兵边界，lowering 改动按 `EmissionPolicy.dynamic_values` 门控，`--mode=canonical` 保留 R89 旧序列化形状。
- **文档**：同步 `Optional[int]`/C 指针 FFI 边界/22 单元/939 例等口径与过时注释；归档 `testing.md` 逐轮实测记录到 `docs/archive/testing-round-records.md`、`dynamic-values.md` 到 `docs/archive/dynamic-values-r144.md`，链接检查 686 个 0 失效。
- **验证**：Win64 `--win64` 与 Linux `--merge` 闸门全绿（Win64 61.37s；Linux WSL ext4 103.03s；Win64 O0/O2 921/921 ok + 18 skipped（939 例），Linux oracle 647 例全过、semantic_diff 24 程序 0 失败、selfbuild 44.49s）。

## [0.953.2.20261225] - 2026-12-25

> 本版按发布指令使用带日期后缀的版本号 `0.953.2.20261225`。

- **动态类型协议**：`object`/`unknown` 接收者支持 property getter/setter 的动态分派，补齐 `getattr`/`setattr`/`hasattr` 与动态方法调用的 bool/float 返回值装箱；动态属性写可在有槽位的类上补写缺失字段，并保持无槽位时的明确 `AttributeError`。
- **容器语义与提升**：修复局部、全局和实例字段赋值遗漏容器提升导致的静默错值；支持嵌套 list/dict 与元组元素的递归提升、typed list/dict 字面量转换；修复字符串键字典提升中键引用未保留导致的 use-after-free。
- **迭代器与内建**：支持 `zip(strict=True)`、`zip()`、`zip(x)`，严格长度错误消息及 `strict` 表达式求值顺序对齐 CPython；修复生成器/异步生成器取消、关闭、`yield from` 清理及迭代器 GC 试算阶段丢失元素等问题。
- **跨模块与异常路径**：修复跨模块函数、继承方法和动态调用的类型传播与字典数值提升；补强异常上下文字符串、异步清理与协程生命周期。
- **回归与文档**：新增动态属性、容器提升、zip 小参数、异步取消与生成器清理等回归用例；同步更新动态属性支持范围文档。

## [0.953.1] - 2026-12-25

- 修复单体自编时对已标注实例字段的重复推断；后续赋值仍按字段声明检查。
- 为脱糖阶段的两个辅助函数添加独立前缀，避免与降级、驱动阶段的同名函数冲突。
- 浮点窗口参考测试使用当前构建目录的运行库，不再依赖开发机的历史构建。

## [0.953.0] - 2026-12-19

> **动态 `object`/`unknown` 域根治 `None`/`False`/`0` 混同，并切换为语义化版本号。**

- **动态值表示**：动态域采用 8 字节规范单例盒：`None` 为进程唯一不可变 `JSONNULL` 盒，`True`/`False` 为唯一不可变 `JSONBOOL` 盒，整数（含 `0`/`1`）保持裸机器字。身份、相等、真值、哈希、容器键与成员、JSON、类型内省与 CPython 对齐；静态类型域（含 `Optional[int]`）保持既有口径，详见 `docs/dynamic-representation.md`。
- **编译器/运行期配套**：类型化列表字面量与 Optional 目标收窄，生成器/协程隐式返回、`with` 清理、异常 traceback、字符串 `translate`、`dict.get` 默认值、文件配置与 JSON 动态值统一走规范盒；新增 `dynamic_none_bool_identity.py` 等回归。
- **文档清理**：归档 C++ 时期 Win64 移植上下文与旧 targets 逐版本记录；更新语言、兼容性、类型窄化、运行时与路线图文档（链接检查 584 个、0 失效）。
- **版本管理**：首次采用 `MAJOR.MINOR.PATCH` 与 `vX.Y.Z` 发布标签；`0.952` 及以前版本号保留历史原样。

> **CHANGELOG 轮转**：0.800–0.952 共 153 个版本、1922 行移到 `docs/archive/changelog-0.800-0.952.md`（2026-12-26）；
> 根文件只保留 0.953 及以后；版本推导仍取首条 `## [0.953.3.20261226]`。
