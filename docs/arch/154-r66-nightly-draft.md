# 154 — R66 nightly T5 脚本草案（2026-12-13）

> 状态：**草案（draft）**。本轮只新增 `tools/nightly_t5.sh`、本文件与 `tools/README.md` 一行入口；
> **没有创建任何 cron/systemd 定时任务，也没有修改 `tools/checkall.sh`**（启用方式见 §7，需人工批准）。
> 基线：master `5d86b7fd`（R65 末）；工作树 `/src/luo-proj/.wt/r66-nightly`（分支 `r66-nightly`）。
> 全部实跑结论来自本树 §8；T5 参考基线数字引用 [153-r65-results.md](153-r65-results.md)。
> 相关：[tools/checkall.sh](../../tools/checkall.sh)、[docs/testing.md](../testing.md)、[AGENTS.md](../../AGENTS.md)。

> **R70 防护**：`/tmp` 可能是 tmpfs（本机 36G），多轨临时件可累积写满（R69 曾因 ENOSPC 导致 T5 批量链接失败）。
> nightly 默认 `TMPDIR=$ROOT/build/tmp`（磁盘卷，`NIGHTLY_TMPDIR` 可覆盖）；dry-run 会打印实际值。CI 同样建议固定 TMPDIR + 定期清理 /tmp。

> **R73 自举 lane（可选）**：`NIGHTLY_SELFHOST=1` 时 nightly 在 T5 之后追加 `tools/nightly_selfhost.sh --lane`——
> seed 构建 + 切换验收（canonical/e2e/tests-run 抽样）+ 回退矩阵/P0 趋势（`build/nightly/selfhost/`，本机实测约 90s）。
> 默认关闭（不改变现有 T5 时长/判据）；失败会记 `[FAIL] selfhost-*` 并使 verdict=fail，证据复制到 `failure/selfhost-lane/`。
> 趋势基线：`build/nightly/selfhost/p0-baseline.txt`（P0 只降不升；`--strict-matrix` 才判失败）。

## 0. 结论（先看这个）

1. **一条命令可跑**：`bash tools/nightly_t5.sh` 就是一次完整 T5（`checkall.sh --merge --full`）的薄包装；
   `--quick` 只跑 `--merge --smoke` 冒烟。包装层不重写任何闸门，只负责锁、日志、JSON、失败留证与保留策略。
2. **产物固定**：每次运行落 `build/nightly/run-<时间戳>/`（`gate.log` + `result.json`，失败时多一个
   `failure/`），`build/nightly/latest` 指向最近一次；目录已被 `.gitignore` 的 `build/` 覆盖，不会进版本库。
3. **失败留证**：checkall 的 T5 并行 lane 日志在 `build/checkall/t5/`，下次运行会被 `rm -rf`；nightly 在失败时
   先把它和日志里引用的 `/tmp/checkall-*` 复制进本次 `failure/`，夜间无人值守也能事后排障。
4. **默认安全**：不传输、不推送、不自动重试、不改基线、不建定时任务；`--dry-run` 明确不建目录、不取锁、不跑闸门。
5. **验证**：`bash -n` 通过；`--dry-run` 有计划的实跑；`--quick` 实跑 PASS（冷跑 40.0s、暖跑 10.0s）；
   锁占用退出 75；`--transfer` / `--push` / 坏参数的退出码符合约定；完整 T5 实跑 306.0s（17 PASS /
   1 FAIL（suite 1 例偶发）/ 3 SKIP），单例与全量套件复跑均 PASS，见 §8.4。

## 1. 定位与非目标

**定位**：把「夜间自动跑一次 T5」拆成可复用的运维件——

- 互斥：`flock` 保证同一 checkout 上同一时间只有一次 nightly 运行；
- 留痕：完整 stdout/stderr → `gate.log`；结构化结果 → `result.json`（供人工/后续面板/CI 读取）；
- 留证：失败时保留 gate 日志与 checkall 临时日志；
- 可控：传输/推送/保留期/并行度全部显式可配，默认关闭有副作用的行为。

**非目标**（本轮刻意不做）：

- 不改 `tools/checkall.sh` 的任何行为（nightly 只是调用者；判据仍以 checkall 汇总为准）；
- 不安装/启用任何定时任务（cron/systemd 只给示例，启用需人工批准）；
- 不自动重试、不自动修代码、不自动 `--write-baseline`、不自动合并/推送仓库；
- 不替代人工判定：`verdict=pass` 只表示「本次 checkall 退出码为 0」，性能/覆盖率等趋势仍需人看；
- 不做跨机器聚合、历史数据库、告警平台集成（JSON 已留好接口，后续可接）。

## 2. 用法

### 2.1 三种模式

| 命令 | 实际执行 | 耗时（本机 R65 树口径） | 用途 |
|---|---|---|---|
| `bash tools/nightly_t5.sh` | `checkall.sh --merge --full`（T5 全套 20 闸门） | 约 3–6 分钟；共享机负载高时更久 | 夜间终局验证 |
| `bash tools/nightly_t5.sh --quick` | `checkall.sh --merge --smoke` | 冷跑 ~40s、暖跑 ~10s（含构建） | 冒烟/验证脚本本身 |
| `bash tools/nightly_t5.sh --dry-run` | 不执行，只打印计划 | <1s | 上定时任务前检查计划 |

注意：`--quick` 映射的是 checkall 的 `--merge --smoke`（秒级冒烟），**不是**旧语义的 `checkall --quick`
（固定 quick 集合、约 60–75s）。nightly 只保留「完整 T5 / 冒烟」两档，避免第三种口径漂移。

### 2.2 选项

| 选项 | 说明 |
|---|---|
| `--dry-run` | 只打印计划（路径、命令、基线、编译器状态、预计时长）；**不建目录、不取锁、不跑闸门** |
| `--quick` / `--smoke` | 冒烟模式，见 2.1 |
| `--wait[=SEC]` | 锁被占用时最多等待 SEC 秒（默认 600）；不带 `--wait` 时非阻塞 |
| `--base REV` | 传给 checkall 的 diff 基线（默认 `origin/master`）；T5 不按改动面裁剪，仅记录 |
| `--jobs N` | checkall 并行度（默认 16，与 checkall 默认一致） |
| `--transfer DEST` | 可选：本次 run 目录 `rsync -a` 到 DEST（默认关闭） |
| `--push` | 可选：执行 `NIGHTLY_PUSH_CMD`（默认关闭；未配置命令时判为推送失败） |
| `-h` / `--help` | 帮助 |

### 2.3 环境变量

| 变量 | 默认 | 说明 |
|---|---|---|
| `NIGHTLY_DIR` | `<repo>/build/nightly` | 产物根目录 |
| `NIGHTLY_JOBS` | 16 | checkall 并行度（`PYADAMAS_TEST_JOBS` 次之） |
| `BUILD_JOBS` | 8 | cmake 构建并行度（与 checkall 约定一致） |
| `NIGHTLY_BASE` | `origin/master` | checkall diff 基线（`PYADAMAS_DIFF_BASE` 次之） |
| `NIGHTLY_LOCK_WAIT` | 0 | 锁等待秒数（`--wait` 的默认值） |
| `NIGHTLY_KEEP_DAYS` | 14 | `run-*` 保留天数（0=不清理；成功/失败同一策略） |
| `NIGHTLY_LOCK` | `$NIGHTLY_DIR/nightly.lock` | 锁文件（一般不用改） |
| `NIGHTLY_TRANSFER` | 空 | 等价 `--transfer` |
| `NIGHTLY_PUSH_CMD` | 空 | `--push` 时执行的命令（默认不推送） |
| `PYADAMAS_BIN` | `build/lead/pyadamas` | 被测编译器；默认路径缺失时 nightly 会自动 configure/build |
| `SUITE_BUILD_DIR` | `build/gfix` | 套件/difftest 构建目录（沿用 checkall 约定） |
| `CHECKALL_STRICT_GIT` | 0 | 传给 checkall：=1 时工作区不干净即判失败（夜间建议开，见 §7） |

其余 `CHECKALL_*`（如 `CHECKALL_PIN_ROUNDS`、`CHECKALL_NET_*`）原样透传给 checkall。

### 2.4 示例

```bash
# 1) 第一次先看计划（零副作用）
bash tools/nightly_t5.sh --dry-run

# 2) 完整 T5（默认）
bash tools/nightly_t5.sh

# 3) 冒烟 + 指定基线与并行度
bash tools/nightly_t5.sh --quick --base origin/master --jobs 8

# 4) 锁被占用时等待 10 分钟再跑（而不是直接退出 75）
bash tools/nightly_t5.sh --wait=600

# 5) 可选：产物 rsync 到日志机（DEST 需预先存在；本地目录会自动创建）
bash tools/nightly_t5.sh --transfer /var/log/pyadamas-nightly

# 6) 可选：push 钩子（默认不推送；命令里可用 NIGHTLY_RUN_ID/NIGHTLY_JSON/... 环境变量）
NIGHTLY_PUSH_CMD="cp \"\$NIGHTLY_JSON\" /var/log/pyadamas-nightly/latest.json" \
  bash tools/nightly_t5.sh --push
```

## 3. 产物与 result.json

### 3.1 目录布局

```
build/nightly/
├── nightly.lock                 # flock 锁文件（0 字节，长期复用）
├── latest -> run-20261213-021901
└── run-20261213-021901/
    ├── gate.log                 # 脚本头 + checkall 完整输出 + 尾部证据说明
    ├── result.json              # 结构化结果（schema=pyadamas-nightly/1）
    └── failure/                 # 仅失败时：
        ├── checkall-t5/L1..L5/  #   从 build/checkall/t5/ 复制（下次 checkall 会删掉原目录）
        └── checkall-*.log       #   日志里引用的 /tmp/checkall-* 临时日志
```

`build/nightly/latest` 是相对符号链接，指向最近一次 run；保留策略只清理 `run-*` 目录，不碰 `latest`。

### 3.2 result.json 字段

示例（实跑输出节选，完整字段见脚本 `write_result_json`）：

```json
{
  "schema": "pyadamas-nightly/1",
  "run_id": "20261213-021901",
  "mode": "smoke",
  "quick": true,
  "verdict": "pass",
  "exit_code": 0,
  "checkall_command": "bash tools/checkall.sh --merge --smoke --jobs 16 --base origin/master",
  "started_at": "2026-12-13T02:19:01+0800",
  "ended_at": "2026-12-13T02:19:41+0800",
  "duration_s": 40.0,
  "repo": { "git_rev": "...", "git_short": "5d86b7fd", "git_branch": "r66-nightly",
            "dirty_files": 1, "base": "origin/master", "base_rev": "..." },
  "host": { "hostname": "...", "nproc": 48, "loadavg_start": "...", "loadavg_end": "..." },
  "env":  { "jobs": 16, "build_jobs": 8, "bin": "...", "suite_build_dir": "...",
            "strict_git": 0, "keep_days": 14 },
  "summary": {
    "parsed": true,
    "gates_total_s": 36.57,
    "passed": 2, "failed": 0, "skipped": 0,
    "failed_items": [],
    "gates": [
      { "name": "suite", "status": "PASS", "seconds": 8.61, "detail": "79 ran ok / 0 失败" }
    ]
  },
  "artifacts": { "log": "...", "result_json": "...", "failure_dir": null, "latest": "..." },
  "delivery": { "transfer_target": null, "push_requested": false, "note": "..." }
}
```

- `verdict`：`pass` / `fail` / `error` / `interrupted`（判据见 §4.1）；
- `summary.gates`：从 checkall 汇总表解析的每一行（name/status/seconds/detail），`seconds` 已从 `mm:ss.ss` 转成秒；
- `summary.gates_total_s`：checkall 汇总表的 TOTAL（并行 T5 下是各闸门耗时之和，**不是**墙钟）；
- `duration_s`：nightly 整体墙钟（含 bootstrap、checkall、留证、传输）；
- `artifacts.*` 是相对仓库根的路径，便于日志/CI 直接引用；`failure_dir` 成功时为 `null`；
- `delivery` 只记录本次的配置（传输目标/是否请求 push），delivery 的执行结果写在 `gate.log` 的 `# delivery:` 行。

### 3.3 保留与清理

默认清理 14 天前的 `run-*`（`NIGHTLY_KEEP_DAYS`，0=不清理），在每次运行结束时执行；失败证据同样受该期限约束。
日志是纯文本、单次 T5 约几十 KB～1 MB，14 天保留的磁盘代价可以忽略。

## 4. 判据

### 4.1 退出码与 verdict

| 退出码 | verdict | 含义 | 定时任务应如何对待 |
|---|---|---|---|
| 0 | `pass` | checkall 退出码 0（所有非 SKIP 闸门通过） | 成功 |
| 1 | `fail` | checkall 退出码 1（至少一个闸门失败） | 失败，人工介入 |
| 2 | `error` | 用法/环境错误（参数、锁文件、编译器 bootstrap 失败等） | 失败，看 gate.log |
| 4 | `pass`（或原 rc） | 闸门通过，但 `--transfer` / `--push` 失败 | 告警但不等于代码回退 |
| 75 | 无（不写 JSON） | 已有 nightly 运行持锁，本次跳过 | 可忽略（上一跑未结束） |
| 130/143 | `interrupted` | 收到 INT/TERM，已尽力终止 checkall 并写兜底 JSON | 人工看原因 |

`verdict` 由 checkall 退出码决定，**不做**二次判定或阈值比较；SKIP（例如本机 perf 不可用、无 AVX512）
不算失败，与 checkall 的语义一致。

### 4.2 怎么读闸门结果

1. 先看 `result.json` 的 `verdict`、`summary.failed`、`summary.failed_items`；
2. 再看 `gate.log` 末尾的 checkall 汇总表（`[PASS]/[FAIL]/[SKIP]` 行 + `失败项：...`）；
3. 失败项对应的 T5 lane 原始日志在 `build/checkall/t5/`（当次），或失败 run 的 `failure/checkall-t5/`（留证）；
4. 需要单点复现时用 checkall 自己的入口（见 §5），不要重跑整晚。

### 4.3 T5 参考基线（R65 末 master，仅作人工对照，不是 nightly 的硬阈值）

| 项 | R65 末参考值（2026-12-13，master `5d86b7fd`） |
|---|---|
| suite | 835 ran ok / 0 失败 |
| difftest | 765 例 / 0 不一致 |
| selfhost-ast / check | 761/761、899/899 |
| selfhost-canonical / e2e / io | 572/572（674,961 行）、36/0、10/0 |
| fixedpoint | PASS（P1==P2 5,266,805 行、stage2==stage3、行为等价 46/48） |
| netbench / win64 / bench-12x4 / cache_key / pin | 全 PASS |
| avx512 / vect / perf | 本机 perf 不可用时 SKIP（不算失败） |

nightly 只记录每次的实测值，不自动与上表比较；趋势对比看 `result.json` 的 `summary.gates` 历史。

### 4.4 机器读取

```bash
jq -r ".verdict, .summary.failed, (.summary.failed_items | join(","))" build/nightly/latest/result.json
jq -r ".summary.gates[] | [.name, .status, .seconds] | @tsv" build/nightly/latest/result.json
grep -E "失败项：" build/nightly/latest/gate.log
```

## 5. 失败处理

夜间失败后按下面顺序处理（**不要**先重跑整晚，也**不要**自动改基线/重试）：

1. **确认失败类型**：`jq -r ".verdict, .exit_code" build/nightly/latest/result.json`；
   - `fail`：真闸门失败，继续第 2 步；
   - `error`：环境/参数/bootstrap 问题，看 `gate.log` 开头是否有 `[bootstrap]` / cmake 错误；
   - `interrupted`：被信号打断（cron 超时、机器重启），看 `gate.log` 尾部；
   - 锁占用（75）：说明上一跑还在跑，等它结束即可，不用处理；
   - `4`：闸门通过但传输/推送失败，查 `gate.log` 的 `# delivery:` 行。
2. **看汇总表**：`gate.log` 末尾 `================ 汇总` 之后的 `失败项：...` 直接列出失败闸门名；
3. **看 lane 原始日志**：当次 `build/checkall/t5/L*/<闸门>.log`，或失败 run 的 `failure/checkall-t5/`；
4. **单点复现**（按闸门选一条，不要跑全量）：

```bash
bash tools/checkall.sh --merge --full --plan        # 先看 T5 会跑哪些闸门
bash tools/checkall.sh --fixedpoint                 # 只复现 stage2 fixed-point
PYADAMAS_TEST_FILTER="<用例名>" bash tests/run_tests.sh build/lead build/lead/pyadamas
PYADAMAS_TEST_FILTER="<用例名>" bash tools/difftest.sh build/lead/pyadamas
bash tools/selfhost_asm_diff.sh build/lead/pyadamas tests/selfhost/asm_cases --canonical  # 自举 canonical 单组
```

5. **定位并修复**：失败闸门对应模块的负责人处理；修完先跑对应单点/局部闸门，再提交；
6. **重跑 nightly**：`bash tools/nightly_t5.sh --dry-run` 看计划，确认树/基线正确后再跑 `--quick` 或完整 T5；
   若失败原因与代码无关（共享机负载、外部依赖），在 commit/记录中写明，不要为了变绿改判据。

**证据保留**：失败 run 的 `failure/` 在 `NIGHTLY_KEEP_DAYS`（默认 14 天）内不会被清理；
超过期限后按策略删除，需要长期保留的关键失败请自行归档到仓库外。

## 6. 与 checkall.sh 的关系

| 维度 | checkall.sh | nightly_t5.sh |
|---|---|---|
| 闸门/判据 | 唯一实现（分层 T0–T5） | 不实现，只调用 `--merge --full` |
| 汇总/退出码 | 汇总表 + 非零失败 | 直接沿用；`verdict` 只做 rc→字符串映射 |
| 日志 | 打印到 stdout；临时日志在 `/tmp` | 全量重定向到 `gate.log`，失败额外留证 |
| 结构化结果 | 无 | `result.json`（schema=1） |
| 互斥 | difftest 有共享 flock；整条命令靠调用者 | nightly 的 flock 保护本 checkout |
| 定时任务 | 无 | 无（示例见 §7，未启用） |

关键约定：

- **不修改 checkall**：nightly 是纯调用者；checkall 的 `--merge --full` 语义变化会直接反映到 nightly。
- **P0 盲区守卫（R73）**：T4 自举改动命中时 checkall 可选跑 `tools/p0_guard.py check`
  （11 个 P0 最小复现的 stage0 基线 / wrapper 回退等价 / 自举直编已知错值基线；有 seed 即跑 ~10–15s，
  无 seed 显式 SKIP，`CHECKALL_P0_GUARD=1` 现场构建）。与 `nightly_selfhost.sh --matrix` 的
  767 例矩阵/P0 趋势互补：前者钉单例三口径，后者看全量趋势。
- **base 只做记录**：T5 固定跑全套、不按改动面裁剪，`--base` 主要用于日志/JSON 里写清「相对哪条基线」。
- **环境透传**：`BUILD_JOBS`、`CHECKALL_STRICT_GIT`、`PYADAMAS_TEST_JOBS` 以及其余 `CHECKALL_*` 都由 nightly
  显式导出/继承给 checkall；`--jobs` 等价于 checkall 的 `--jobs`。
- **首次运行自举**：若 `build/lead` 未 configure 或 `build/lead/pyadamas` 不存在，nightly 会先
  `cmake -S . -B build/lead -G Ninja -DCMAKE_BUILD_TYPE=Release` + `cmake --build`，保证 checkall 的
  build 闸门有东西可增量构建。自定义 `PYADAMAS_BIN` 缺失时不会乱建，直接判 `error`。
- **并发**：nightly 的 flock 只约束 nightly 自己；人工另开的 `bash tools/checkall.sh` 不会自动等它。
  推荐 nightly 用**专用 checkout**；若必须与人工共用，人工跑闸门前用 
  `flock build/nightly/nightly.lock bash tools/checkall.sh --merge --full` 串行化（或在另一 checkout 跑）。

## 7. 定时任务启用方式（需人工批准，本轮不启用）

> 本节只是**草案**。真正写 crontab / 建 systemd unit 前，需要人工确认：机器、checkout 路径、账号、
> 失败通知方式、磁盘配额与 T5 时段（避免与白天开发/其他代理抢 CPU）。本轮仓库内**不创建**任何定时任务。

前置检查：

- 专用 checkout（推荐 `/srv/pyadamas-nightly`），`git remote` 可用、工作区干净（建议 `CHECKALL_STRICT_GIT=1`）；
- 依赖齐全：`cmake`、`ninja`、`gcc/g++`、`as`、`python3`、`flock`、`rsync`（可选）、Go（pin 闸门需要）；
- 磁盘：构建目录约 2–3 GB（首次全量），`build/nightly/` 日志按 14 天保留约几十 MB；
- 时段：T5 约 3–6 分钟，但共享机负载高时可到 10 分钟以上，建议放在凌晨且与其他人错开。

### 7.1 cron 示例（人工批准后执行）

```cron
# 每天 02:30 跑 T5；脚本自带 flock，退出码 75 表示上一跑仍在进行（可忽略）
MAILTO=dev@example.com
30 2 * * * cd /srv/pyadamas-nightly && /usr/bin/bash tools/nightly_t5.sh >>/var/log/pyadamas-nightly.cron.log 2>&1
```

说明：nightly 的 `gate.log`/`result.json` 已留完整证据，cron 的重定向日志只作兜底；若用 `MAILTO` 收
非零退出，注意 75 是 skip、4 是传输失败，可按需包装成不同告警级别。

### 7.2 systemd timer 示例（人工批准后执行）

`/etc/systemd/system/pyadamas-nightly.service`：

```ini
[Unit]
Description=PyAdamas nightly T5 gate
After=network-online.target

[Service]
Type=oneshot
User=pyadamas
WorkingDirectory=/srv/pyadamas-nightly
Environment=CHECKALL_STRICT_GIT=1
ExecStart=/usr/bin/bash /srv/pyadamas-nightly/tools/nightly_t5.sh
TimeoutStartSec=1800
Nice=10
# 可选：传输到日志机
# ExecStartPost=/usr/bin/rsync -a /srv/pyadamas-nightly/build/nightly/latest/ /var/log/pyadamas-nightly/latest/
```

`/etc/systemd/system/pyadamas-nightly.timer`：

```ini
[Unit]
Description=Run PyAdamas nightly T5 every night

[Timer]
OnCalendar=*-*-* 02:30:00
Persistent=true
RandomizedDelaySec=300

[Install]
WantedBy=timers.target
```

启用命令（**需人工批准**）：

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now pyadamas-nightly.timer
systemctl list-timers pyadamas-nightly.timer
systemd-analyze calendar "*-*-* 02:30:00"   # 校验 OnCalendar 表达式
```

建议先手动跑 3–5 晚，确认 `result.json` 稳定且失败证据够用，再上 timer；启用后至少观察一周的
`verdict` 与 `duration_s`，再决定是否接告警。

## 8. 验证记录（2026-12-13，本树实跑）

环境：`/src/luo-proj/.wt/r66-nightly`（分支 `r66-nightly`，基于 master `5d86b7fd`），48 逻辑核，
共享机 loadavg 5–8；编译器由 nightly 首次运行时 configure + 构建（`build/lead`，冷构建约 30s，本机 `PYADAMAS_USE_CCACHE=ON`）。

### 8.1 语法与 dry-run

| 命令 | 结果 |
|---|---|
| `bash -n tools/nightly_t5.sh` | 通过（退出码 0） |
| `bash tools/nightly_t5.sh --dry-run` | 退出码 0；打印计划（模式/命令/路径/锁/基线/编译器状态/预计时长），未创建任何目录 |
| `bash tools/nightly_t5.sh --dry-run --quick` | 退出码 0；模式正确切到 `--merge --smoke` |

### 8.2 `--quick` 冒烟实跑

| 轮次 | 墙钟 | verdict | 解析到的闸门 |
|---|---|---|---|
| 冷跑（首次，含 configure+build） | **40.0s** | `pass` | suite `79 ran ok / 0 失败`；selfhost-canonical `pass=10 fail=0` |
| 暖跑（缓存就绪） | **10.0s** | `pass` | suite 8.05s；selfhost-canonical 1.18s；`gates_total_s=9.23` |

`result.json` 通过 `python3 -m json.tool` 校验；`build/nightly/latest` 符号链接与 `failure_dir=null` 均符合预期。

### 8.3 锁 / 传输 / 推送 / 参数边界

| 场景 | 命令 | 结果 |
|---|---|---|
| 锁被占用 | 另开进程 `flock -n build/nightly/nightly.lock -c "sleep 3"` 后跑 `--quick` | 退出码 **75**，不产生新 run 目录 |
| 传输成功 | `--quick --transfer /tmp/nightly-transfer` | 退出码 0；目标目录出现 `gate.log`、`result.json` |
| 传输 + 未配置 push | `--quick --transfer /tmp/... --push` | 退出码 **4**（闸门 pass，推送失败）；传输本身成功 |
| push 钩子 | `NIGHTLY_PUSH_CMD="echo push-hook-ok" --quick --push` | 退出码 0，`gate.log` 记 `# delivery: push hook ok` |
| 非法参数 | `bash tools/nightly_t5.sh --bogus` | 退出码 **2**（用法错误） |

### 8.4 完整 T5 实跑（默认模式）

本次实跑（默认模式，run=`20261213-022105`，2026-12-13 02:21–02:26）：

| 项 | 结果 |
|---|---|
| 墙钟 | **306.0s（5m06s）**；5 lane 并行，结束 loadavg 6.46 |
| verdict / exit_code | `fail` / **1**（唯一失败项 = suite 的 1 例偶发，见下） |
| 闸门统计 | `summary.passed=17, failed=1, skipped=3`；`gates_total_s=749.04`（lane 耗时之和，非墙钟） |
| PASS（17） | build、netbench、difftest（765/0）、check_size、binary_size、win64_target、mn_skeleton、selfhost-ast（761/761）、selfhost-check（899/899）、selfhost-canonical（572/572、674,961 行）、selfhost-e2e（36/0）、selfhost-io（10/0）、fixedpoint（PASS：P1==P2、stage2==stage3、行为等价 46/48）、cache_key、bench-12x4（48/48）、git-status、pin-realistic |
| FAIL（1） | suite：`834 ran ok / 1 失败`（失败例 `163_stdlib_typing.py`，OUTPUT DIFF） |
| SKIP（3） | avx512_vect、vect-variants、perf-baseline（本机 perf 不可用，与 checkall 语义一致，不算失败） |
| 失败证据 | 已按设计保留：`failure/checkall-t5/L1/suite.log`，以及从 `/tmp` 复制的 `failure/checkall-suite.GYlGOs` |

失败细节与复跑结论：

- `163_stdlib_typing.py` 的失败不是输出错，而是**链接期**错误：
  `ld: temp_stack: TLS definition in build/lead/rt.o section .tbss.temp_stack mismatches non-TLS reference in build/lead/modcache/typing-v0-.../mod.o`；
  即 T5 并行 lane 下模块缓存里的 `mod.o` 与 `rt.o` 的 TLS 归属不一致（模块缓存/并发构建态偶发；
  本轮只加 tools/docs，不进入生成代码，且该用例单跑与全量套件复跑均 PASS，不是本轮改动引入）。
- 单例复跑：`PYADAMAS_TEST_FILTER='163*' bash tests/run_tests.sh build/gfix build/lead/pyadamas` → **PASS**；
- 全量套件复跑（`PYADAMAS_TEST_JOBS=16 bash tests/run_tests.sh build/gfix build/lead/pyadamas`）→
  **835 ran ok / 0 失败（RC=0）**。
- 结论：这次 T5 的 `fail` 是 suite 的 1 例环境/并发偶发，nightly 的判据与留证链路按预期工作
  （失败 JSON + `failure/` 目录可直接定位到 lane 原始日志）。建议 lead 在专用 checkout 上再跑一次完整 T5
  作为 R66 基线；若复现，再按 module cache 竞态单独排查。

### 8.5 产物有效性

- `result.json` 可被 `jq`/`python3 json` 解析，`summary.gates` 的 `seconds` 已按汇总表 `mm:ss.ss` 转秒；
- `gate.log` 头部含 run_id/git/命令/环境快照，尾部含结束时间、exit_code、duration、loadavg；
- 失败时 `failure/checkall-t5/` 复制 T5 lane 日志（`build/checkall/t5` 会在下次 checkall 开头被清空）；
- 保留策略只匹配 `run-*` 目录（`latest` 是不被清理的符号链接）。

## 9. 已知限制与后续

1. **锁只约束 nightly 自己**：人工 `checkall` 不读 `build/nightly/nightly.lock`；共用 checkout 时需人工串行化（§6）。
2. **不 fetch**：基线取本地 `origin/master` ref；需要最新远端基线时由外部先 `git fetch`（nightly 不联网）。
3. **单 checkout、无聚合**：每次只测当前 checkout；多机器/多分支聚合留给后续 CI 或面板。
4. **`--quick` 不是完整验证**：只跑 smoke 子集；正式判据仍是完整 T5。
5. **传输/推送是尽力而为**：rsync 目标需预先存在（远端目录不自动创建）；push 钩子语义由配置者自定。
6. **首次运行成本**：无 `build/lead` 时会全量 configure+build（本机 ccache 下约 30s，冷机可能几分钟）。
7. **后续可接**：CI（把 `verdict`/`result.json` 当 artifact）、失败自动开 issue、历史趋势图、M2/M4/corpus 指标写进 JSON。
