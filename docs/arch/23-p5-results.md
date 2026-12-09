# 23 — P5 结果（2026-12-09）：P0 收尾、p1 遗留 devirt、旧分支结账

> 本轮两路并行：P0 剩余边界（内建 `getattr()/hasattr()` 完整解析、unknown 接收者方法调用兜底）与旧分支 `p1` 的虚调用去虚拟化移植。另结账了 del2 / loader 两个旧分支。

## 0. 最终状态

- master `f37a5b5e`；full 闸门 TOTAL **2:26.91**（suite **754/0**、difftest 685/0、cache_key 26/26、bench-12x4 48/48）。
- 默认路径 asm 语料逐字节不变。

## 1. P0 收尾：内建 getattr/hasattr + unknown 方法调用

- 运行期 `rt_dyn.c`：属性链重构为 `dyn_attr_chain`；新增 `pa_dyn_get_attr_or`（缺省值）、`pa_dyn_get_attr_need`（CPython 形态 AttributeError）、`pa_dyn_has_attr`（dict/字段/方法名/dunder）。
- 内建 `getattr(obj, name_var[, dflt])` / `hasattr(obj, name_var)` 的非字面量名路径改走完整链（旧实现只看动态 dict，静态字段/方法/`__getattr__` 全不认，属静默错值）。
- unknown 接收者 `obj.m()` 缺方法：`pa_dyn_resolve_site` 名字表失配后取 dict/`__getattr__` 的可调用值，用「丢 self」适配器闭包（`__pa_dynbound_<argc>`）按统一约定调用；argc>5 或非可调用值给清晰 TypeError。
- `pa_dyn_unbox_f64` 改为先安全分类（原实现无条件按指针读 RC 头，int 实参传 float 形参会段错误）。
- 新用例与 CPython 3.14 逐字节一致：`dynattr_getattr_builtin`、`dynattr_unknown_call`、`modules/xmod_dynattr_builtin`。
- 已知边界：零捕获静态函数值不在 RC 索引（动态兜底只支持堆闭包）；内建 getattr 非字面量名取方法值仍报 AttributeError（hasattr 为 True）；float/bool 静态字段动态读到 unknown 域仍为裸位模式；回调 arity 不匹配无运行期检查。

## 2. 旧分支 `p1`：虚调用去虚拟化（移植，默认关）

- 老分支 `p1`（比 master 旧 913 提交）的 `devirt_vcall` 判据移植进 `src/opt/devirt.cpp`：入口模块 + 无 import + 槽非空实现唯一 + 目标无闭包 env + 形参=实参+1 → VCall 改 CallDirect。
- `PYADAMAS_DEVIRT_VCALL` 默认关、进缓存键；只改 op/idx/args，不动 CFG/槽表/类型。
- 验证：flag-on suite 全绿、`difftest` **683/0**（覆盖 312 个直调点）；flag-off asm 逐字节不变。
- **负结论**：对现有语料几乎无收益（18 个 bench 里只有 binary_trees 1 个构造点可直调；obj_dispatch 的 3 个槽全部多实现）。保持 opt-in，不默认开。

## 3. 旧分支结账

- `del2`（0.538 `__del__` 第一半）已被 master 的 0.539/0.951 版本取代；`loader`（0.551 check 侧按请求方放行）已被 0.552 版本取代。两个分支与 worktree 删除（内容已在 master）。
- `tags` / `walkfix` 已合并，worktree 清理。

## 4. 闸门

- full：suite 754/0、difftest 685/0、cache_key 26/26、bench 48/48、check_size、win64、mn_skeleton。
- quick：228 ran ok / 160 difftest / 全 PASS。
