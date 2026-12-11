# 98 — R45 结果：语料网关 B03/B04（accepted 38→43、B04 179→72）+ 结构化 IR 框架（348/348 逐字节）+ stage1-full 全绿（2026-12-11）

> 两轨：① **语料网关 B03/B04**——native 模块成员表（由 `stdlib/sigs/*.pysig` 机械生成，40 常量+133 函数）+ import/from-import 降级 → accepted **38→43**、IR 逐字节 33→38、B04 **179→72**、B03 **41→11**；② **结构化 IR 框架**——`selfhost/ir_model.py`（IR 文本⇄对象模型）**348/348 parse→emit 逐字节**，opt_fold 迁移到框架（收益与 R44 逐字节一致），为 tier C/D 优化 pass 铺路。

## 0. 闸门

- **T5（--merge --full）全绿**（含 net/pin/realistic）；**stage2 fixed-point PASS 109.8s**（P1==P2、stage2==stage3、行为等价 40/48）。
- stage1 分层 **6/6 ACCEPT**，**stage1-full（L5_full，整个编译器）达成**；L5 canonical 基线 **348/348**、L5 全口径 all_ok=True（check/ir/asm）。
- canonical **348/348**（368,101 行 asm）；IR 框架 parse→emit **348/348 逐字节**（0.99ms/例）；check_size（含 selfhost 1200 硬限）通过。

## 1. 语料网关 B03/B04（gateway）

- 新增 `selfhost/lower_native.py`（711 行，manifest lower 组第 4 段）：**由 `stdlib/sigs/*.pysig` 机械生成的 native 模块成员表**（math/os/os.path/time/sys/random/net/re：40 常量 + 133 函数），按 stage0 -O0 逐字节降级：`import` 零指令 + 模块别名、`from X import` 全局声明/常量初始化、成员调用 `call.rt pa_<mod>_<fn>`、int→float convert、缺省实参字面量、堆返回 `pa_rc_temp`、`os.path.join` 变长 list 装配。
- 接入 typecheck/lower/asm（拆段文件）+ asm SysV 编组（float→xmm/int→rdi，按 dst 取 xmm0/rax）+ `math.sqrt` stage0 内联 fast path。
- 数据（tests/run 739）：**accepted 38 → 43**，IR 逐字节 33→38、asm 逐字节 31→36（新增 5 例全 IR+asm 逐字节：net_getpeername/getsockname/resolve/sockopt/native_sigs_members2）；**B04 import 179→72（−107）、B03 from-import 41→11（−30）**，未归因 0；新增 13 canonical 用例（60/63 probe 逐字节，3 例 fail-closed）。
- 剩余 B04 大头 = **纯 Python stdlib 模块**（json/base64/itertools/glob…，需模块编译能力，另立「stdlib 源模块编译」项）；B03 剩余 = `from python import`、pathlib.Path/collections 类、star-import。
- fail-closed：from-import `as` 别名、`import a.b`、star-import、`math.inf/nan` 常量（需 inf/nan 常量支持）。

## 2. 结构化 IR 框架（irframe）

- 新增 `selfhost/ir_model.py`（1120 行）：canonical IR 文本 ⇄ Module/Func/Block/Inst 对象模型；遍历/CFG(succ,pred)/use-def/字符串池/pass 注册驱动；未知 op fail-closed。
- **字节保真**：348/348 份 canonical 中间 IR parse→emit 逐字节；991 函数 use-def 自检 dup_def/undef_use/bad_target 全 0；编译版 pa_irframe **0.99ms/例**。
- opt_fold 迁移到 IRInst 级：`--opt=fold` 的 IR/asm 与 R44 基线 **348/348 + 348/348 逐字节相同**；IR 行 −2.99%、指令行 **−3.79%**、asm −1.05%（与 R44 完全一致）；默认路径零调用、逐字节不变。
- manifest 新增 `ir` 组（顺序 parser→asm→lower→ir→opt→pc）；bf2 L5 缓存指纹补 `ir_model`+`opt_fold`（修 R44 遗留）。
- **框架能力评估**：tier A/B pass 30–60min/个；首个 tier C（LICM）**3.5–6h**（支配树 0.5–1h、自然循环+preheader 1–1.5h、不变量/安全 1–1.5h、hoist+验证 0.5–1h），后续复用 2–4h/个，tier D 3–6h/个。
- 负结论：文本层确实只够 tier A/B——框架消掉文本陷阱与一次性解析/重发射成本，但 tier C/D 重头（支配/循环/别名/CFG 手术）仍在；fold 的 asm −1.05% 性能杠杆结论不变。

## 3. 下一步（R46）

1. **stdlib 源模块编译**（B04 剩余大头）：让 selfhost canonical 支持 `import.module` + 模块源码编译（按 stage0 modules 口径）→ 目标 accepted 43→100+。
2. **B02+B01**（注解形态 107 + 其他 49）：unknown/推断域收敛（R44 路线图第二阶段）。
3. **优化器 tier C**：LICM（3.5–6h）作为框架首个验证 pass；随后 inline/BCE 按基准命中排序。
4. **生产化**：27 桶路线图复测节奏（每阶段 accepted + IR 逐字节双数字）；stage2 行为等价扩展。
