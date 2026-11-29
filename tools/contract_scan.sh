#!/bin/bash
# 契约迁移扫描（0.870）：用严格契约模式扫语料，产出「未标注清单」。
#
# 用法：
#   bash tools/contract_scan.sh              # 扫 tests/modules/*/main.py（入口严格模式）
#   bash tools/contract_scan.sh --deps       # 同时契约检查依赖模块/stdlib（迁移清单更长）
#   bash tools/contract_scan.sh --run        # 额外扫 tests/run/*.py
#   bash tools/contract_scan.sh <file...>    # 指定文件
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
BIN=${PYADAMAS:-$ROOT/build/lead/pyadamas}
cd "$ROOT"
DEPS=0; RUN=0; FILES=()
for a in "$@"; do
    case "$a" in
        --deps) DEPS=1 ;;
        --run) RUN=1 ;;
        *) FILES+=("$a") ;;
    esac
done
if [ ${#FILES[@]} -eq 0 ]; then
    for d in tests/modules/*/; do FILES+=("${d}main.py"); done
    [ "$RUN" -eq 1 ] && for f in tests/run/*.py; do FILES+=("$f"); done
fi
env_extra="PYADAMAS_STRICT_CONTRACT=1"
[ "$DEPS" -eq 1 ] && env_extra="$env_extra PYADAMAS_STRICT_CONTRACT_DEPS=1"
# 入口是程序不是库：默认扫「入口 + 依赖」= 用 --imports 让依赖模块受契约检查。
ok=0; bad=0; total=0; other=0
tmp=$(mktemp); trap 'rm -f "$tmp"' EXIT
for f in "${FILES[@]}"; do
    total=$((total+1))
    if env $env_extra "$BIN" check --imports "$f" >/dev/null 2>"$tmp"; then
        ok=$((ok+1))
    else
        n=$(grep -c '契约' "$tmp" || true)
        if [ "$n" -eq 0 ]; then
            other=$((other+1))
            echo "NOTE $f  (非契约错误，不计入迁移进度)"
            continue
        fi
        bad=$((bad+1))
        echo "FAIL $f  (契约错误 $n)"
        grep '契约' "$tmp" | head -2 | sed 's/^/    /'
    fi
done
echo "----"
printf '总计 %d：通过 %d，契约失败 %d，其它错误 %d（deps=%d）\n' "$total" "$ok" "$bad" "$other" "$DEPS"
