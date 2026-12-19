# bench/selfhost —— 自举构建规模基准语料

回答「pa 编译器编译大程序要多久、拐点在哪」的语料与测量脚本，产物用于
[docs/arch/69-selfhost-scale.md](../../docs/arch/69-selfhost-scale.md)。

## 文件

| 路径 | 内容 | 是否入库 |
|---|---|---|
| `gen_scale.py` | 语料生成器（可复现；构造与命名规则见文件头注释） | 是 |
| `run_scale.py` | 测量脚本：冷构建 3 rep 中位 + 峰值 RSS + 产物/输出一致性 | 是 |
| `core_stdlib.py` | 真实语料基座：43 个 `stdlib/*.py` 模块合并成单模块（7546 行） | 是 |
| `scale_10k.py` | 单模块 10k 行（1 份 core + filler + driver） | 是 |
| `scale_{30,60,100}k.py` | 单模块 30/60/100k 行 | 否（生成，~6 MB） |
| `axis_blocks_k*.py` | 单函数 K 个连续 if 分支（块数轴） | 否（生成，~0.3 MB） |
| `axis_funcs_m*.py` | 单模块 M 个小函数（函数数轴） | 否（生成，~0.9 MB） |
| `selfhost_sim/nmod35/` | 35 模块 / 98129 行 + 全 import 的 main（自举构建形状） | 否（生成，~3.4 MB） |
| `results.json` / `results.md` | 最近一次实测原始数据 + 表格 | 是 |

大文件不入库（仓库现有最大文件 <1 MB），一条命令即可重新生成（~20 s）：

```bash
python3 bench/selfhost/gen_scale.py all          # 生成全部语料
python3 bench/selfhost/run_scale.py \
    --pyadamas build/lead/pyadamas --reps 3      # 生成 + 全量测量（~8 min）
```

## 口径提醒

- 测量必须绕开缓存：脚本每 rep 用全新 `PYADAMAS_CACHE_DIR` + `PYADAMAS_NO_PROGCACHE=1`
  + `--rebuild`；直接手跑 `build` 会命中 progcache（~0.04 s，不是编译时间）。
- 多模块构建默认已并行（`PYADAMAS_JOBS=min(8,核数)`）；串行口径显式
  `PYADAMAS_JOBS=1`。
- 真实 stdlib 语料作为「项目模块」不满足导出契约（少数 stdlib 模块本身依赖宽松
  契约，如 weakref），selfhost_sim 测量时用 `PYADAMAS_STRICT_CONTRACT=0`；契约检查
  是独立静态扫描，不影响本报告关心的编译吞吐。
