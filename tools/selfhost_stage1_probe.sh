#!/usr/bin/env bash
# tools/selfhost_stage1_probe.sh -- stage1 前端里程碑探针（薄壳；实现见同名 .py）
#
# 回答：pa_compiler 还要补哪些项，才能编译「拼合的自举前端」（lexer+parser+desugar）
# 并在 tests/run 语料上 100% 复现 stage0 tokens/ast。
#
# 典型用法：
#   bash tools/selfhost_stage1_probe.sh                     # 默认 stage0=build/lead/pyadamas，语料前 30
#   bash tools/selfhost_stage1_probe.sh --corpus-limit 0    # 全语料
#   bash tools/selfhost_stage1_probe.sh --keep --work /tmp/p1
#   PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_probe.sh
#
# 说明：
#   * 不构建 C++ 编译器；只用现成 stage0 编译 pa 源码（frontend 拼合件 + pa_compiler）。
#   * 不修改 selfhost/*.py；拼合/改名/派生 driver 全部在 work 目录内生成。
#   * 退出码：0 = 探针完成且 stage0 基线 100% 对拍；1 = 基线 diff；2 = 环境/构建问题。
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
exec python3 "$ROOT/tools/selfhost_stage1_probe.py" "$@"
