#!/usr/bin/env bash
# tools/selfhost_l5_baseline.sh -- R41 L5 基线回归（薄壳；实现见 selfhost_splice.py l5base）
#
# 做什么：
#   * tools/selfhost_splice.py gen 生成 L5 拼合件（前端 L4 + lower 三段 + asm 四段 + pa_compiler
#     驱动；R41 起拆分边界的 6 组重复绑定在拼接期确定性去重，L5 dup_tops 必须为 0）；
#   * stage0 编 L5 一层（不构建 C++ 编译器；只复用 stage0 二进制）；
#   * tests/run 全语料 tokens/ast/check 对拍（口径同 stage1 §3，要求 100%）；
#   * 可选：--canonical 加跑 tests/selfhost/asm_cases 的 canonical 全链（IR/asm 逐字节）；
#   * 可选：--check-diff 加跑 tests/run+fail+strict 的 check 扩展差分（fp 必须为 0）。
#
# 典型用法：
#   bash tools/selfhost_l5_baseline.sh                     # 快速：tokens/ast/check 100%
#   bash tools/selfhost_l5_baseline.sh --canonical          # + IR/asm 逐字节
#   bash tools/selfhost_l5_baseline.sh --canonical --check-diff   # L5 全口径
#   PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_l5_baseline.sh
#
# 退出码：0 = 全部门达标；1 = 有 diff；2 = 环境/拼合失败。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_splice.py" l5base "$@"
