# 自举验证队列：开发不中断，合并只认证实际测试的树

> 归档：原 `docs/selfhost-train.md`（2026-12-18 归档）。当前文档入口见 [docs/index.md](../index.md) 与 [docs/testing.md](../testing.md)。

适用于同机、同一 Git 仓库下的多个可信 worktree。需要 Linux、Python 3（标准库 SQLite、fcntl）、支持 `merge-tree --write-tree` 的 Git、Ninja 和现有工具链。队列本身不是沙箱，候选中的 CMake、脚本、编译器和用例会以 worker 身份执行；不要提交不可信代码。

## 最短路径

从有新版工具的工作树运行。先由集成人选择**已知基线提交**，随后每位代理只提交本分支已提交的 SHA。`freeze` 只写队列配置，不冻结 Git 分支，不会阻止别人提交。

```bash
# 集成人：本轮以当前 master 的提交为基线（也可以直接指定 SHA）
python3 tools/selfhost_train.py freeze master

# 每位代理：在自己的 worktree 提交代码后执行，得到 JSON ticket 后继续开发
python3 tools/selfhost_train.py submit --label lower --mode micro
python3 tools/selfhost_train.py submit --label lower --mode merge

# 集成人：一次性排空现有队列；或使用下文两个长期 worker
python3 tools/selfhost_train.py run --split --jobs 8 --build-jobs 6
python3 tools/selfhost_train.py status
python3 tools/selfhost_train.py status --json --limit 50
```

旧 worktree 没有脚本时，从旧 worktree 调用新版脚本的绝对路径；仓库和 HEAD 均按调用目录解析。**实际执行的闸门脚本来自候选快照**，不是调度器所在目录。只传 `submit` 遇到未提交文件会拒绝；显式传 `HEAD` 只取提交内容。未 freeze 时可直接 `submit --base <SHA> <候选SHA>`。

## 多代理同时开发

在两个独立终端分别运行，避免微测排在不动点后面。`--watch` 前台常驻，Ctrl+C 或 SIGTERM 停止；无安装服务、定时器或自动 Git 操作。不要与不指定 `--lane` 的全车道 worker 同时运行。

```bash
python3 tools/selfhost_train.py run --watch --lane fast --jobs 5 --build-jobs 4
python3 tools/selfhost_train.py run --watch --lane gate --jobs 10 --build-jobs 6 --split
```

| 车道 | 模式 | 适用范围 | 可用于 verify |
|---|---|---|---|
| fast | micro | 先增量构建，4 个语义用例 + 5 个 canonical | 否 |
| fast | smoke | 冒烟套件 + 12 个 canonical | 否 |
| gate | merge（默认） | 按相对冻结基线的改动面调用 `checkall.sh --merge` | 仅对应日常门 |
| gate | full | `checkall.sh --merge --full`；轮末/发布，不复用开发参考包与拼合缓存 | 可要求 `--full` |

每个 worker 只同时跑一个批次。`--jobs`、`--build-jobs` 是传递给现有脚本的并行度，不是机器硬配额；T5 内部仍有多个 lane，性能测量时应暂停其他重任务。默认一次取最多 4 个同基线同模式请求，`--batch-size 1` 可要求单独测；`--once` 只取一批。想保证多个提交同时入队时，**同一次** `submit <分支A> <分支B>`，且批大小覆盖候选数。

## 怎样安全使用验证结果

1. 请求按 `(base SHA, tip SHA, mode)` 去重，只有 queued/running 共用票据；已完成的重复请求会重新验证。移动分支、再次 freeze 都不修改已有票据。
2. worker 按票号将各提交合到冻结提交上，快进或生成仅由私有引用保留的临时合并提交，不切换开发目录，不改 master、不推送。存在冲突则留下 `conflict` 和冲突路径，不自动解冲突。
3. `status` 返回票号和批号。**票据通过是指所在批次通过**，不是任意子集通过。`--split` 仅在普通失败/冲突时对半诊断；父批次保留红灯，两半都绿不能把父批改绿。组合失败、重新排序、人工解冲突或基线推进后都应重提最终组合。不同批次不会自动串接；下一批要包含上一批时必须显式推进基线或提交累计候选。
4. 集成人复核合并内容后，核对要提升的已提交树，不能凭旧票号放行：

```bash
# 例如 12 是 status 的 run 编号，不是 ticket；查看待验合并结果
git show --stat refs/pa-train/runs/12
python3 tools/selfhost_train.py verify 12 refs/pa-train/runs/12 --base master
# 或在人工集成的私有分支上核验已提交的 HEAD，要求轮末 T5
python3 tools/selfhost_train.py verify 12 HEAD --base master --full
```

`verify` 检查成功模式、基线、祖先关系和整树 SHA；未传 `--base` 则按当前 freeze，比对的是提交而非工作区。请在实际合并前用稳定分支当前值显式校验 `--base`。它不代替代码评审、发布审批或自举默认翻转的 G0–G5。可选检查如 `perf`、没有 seed 的 `p0-guard` 可能按原闸门规则 SKIP，详查日志。

## 缓存和排障

- 主工作树 `build/selfhost-train/` 内有 SQLite WAL、`run-N.log`、缓存与两个独立 detached worktree（`fast-worker` / `worker`）。`run --lane all` 持两把锁并只用 `worker`。不要在 worker 内手改文件或运行另一个构建。私有 Git 引用在 `refs/pa-train/inputs/`、`refs/pa-train/runs/`，会保留提交；不自动回收，注意磁盘用量。
- `--timeout` 默认每个外部命令 1800 秒。超时或停止时结束该进程组；崩溃重启后当前车道的遗留批次标记 interrupted、票重新排队。锁冲突时只查询状态，不删锁。若提示工作树脏，先查看相应工作树的 `git status`，保留现场并人工处理。
- 开发队列默认启用 `PYADAMAS_TRAIN_REF_CACHE` 和 `PYADAMAS_TRAIN_SPLICE_CACHE`。参考按 stage0、源码与路径、编译契约、优化档和输出种类区分；有导入的用例重新生成。路径不同不保证命中。canonical 仍逐字节比较 IR 和 asm；运行抽样按全局序号，而非每个并行子进程重新计数。
- `selfhost_splice.py gen --l5-only` 只构造 L5；开发缓存复用模块预处理和重命名/校验，仍做最终全局校验。未显式启用的普通拼合、固定点 `--no-cache` 和 T5 不走这条快速路径。
- 切换验收可单独用 `SELFHOST_SWITCH_REF_CACHE=/绝对路径 bash tools/selfhost_switch.sh --verify --quick`。`selfhost_refs.py --stage0 ... --cases ... --out ... --cache ...` 继承当前 shell，不自动替你设置 canonical 契约。不同契约之间不共享答案。
- 回归：`python3 tests/test_selfhost_train.py`、`python3 tests/test_train_refs.py`、`python3 tests/test_train_splice.py`、`bash tools/bootstrap_fixedpoint2.sh --selftest`。前者在临时仓库用轻量闸门验证真实 Git 和 SQLite 行为，不会切换当前工作树。
