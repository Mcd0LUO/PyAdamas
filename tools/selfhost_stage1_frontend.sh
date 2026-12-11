#!/usr/bin/env bash
# tools/selfhost_stage1_frontend.sh -- R37 stage1 前端分层验收（薄壳；实现见 selfhost_splice.py）
#
# 做什么（a-d 见 docs/arch/87-r37-splice.md；L5 见 docs/arch/94-r40-stage1-full-prep.md）：
#   a) stage0 编 L0..L3 拼合件（lexer/parser/desugar 确定性改名），tests/run 全语料 tokens/ast 对拍；
#      R40 起还有 L4_typecheck 与 L5_full（整个自举编译器 26751 行）；
#   b) pa_compiler canonical 逐层尝试，记录 accept / 首个错误；
#   c) 被接受的层自动 emit -> cc 链接 -> 该层驱动模式的全语料对拍（阶段里程碑判定）；
#   d) 输出 report.md + summary.json（含 G1..G20 缺口清单对接）；
#   e) L5 基线（R40/R41）：stage0 编 L5 -> canonical 全链，对 stage0 `ir -O0`/`asm -O0` 逐字节；
#      R41 起拼接期对 compiler 段拆分边界的 6 组重复绑定确定性去重（L5 dup_tops 必须为 0）；
#      --no-l5 跳过、--l5-check-diff = L5 全口径（check/ir/asm，任一不达标返回 1）、
#      --require-stage1-full 卡 L5 被 pa_compiler 接受。L5 日常回归更快：
#      bash tools/selfhost_l5_baseline.sh --canonical --check-diff（只构建 L5 一层）。
#
# 典型用法：
#   bash tools/selfhost_stage1_frontend.sh                    # 全语料；默认 stage0=build/lead/pyadamas
#   bash tools/selfhost_stage1_frontend.sh --corpus-limit 30  # 快速自检
#   bash tools/selfhost_stage1_frontend.sh --hook-self-check  # 用 stage0 asm 代跑，验证判定钩子
#   bash tools/selfhost_stage1_frontend.sh --require-stage1   # 最终闸门：未达成返回 1
#   PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_frontend.sh
#
# 说明：
#   * 不构建 C++ 编译器；不改 selfhost/*.py；生成物全部写 work 目录（默认 mktemp）。
#   * 退出码：0 = harness 跑完且 stage0 基线 100%；
#             1 = 基线 diff（或 --require-stage1 未达成）；2 = 环境/构建/拼合校验失败。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_splice.py" stage1 "$@"
