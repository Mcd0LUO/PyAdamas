#!/usr/bin/env bash
# check_size.sh —— 工程规模检查
#
# 规则：
#   1. 单个源文件超过 1200 行 → 直接失败（允许清单里的除外）。
#   2. 单个函数超过 300 行 → 只打印警告，不失败。
#      （函数长度是重构提示，不是硬约束；文件规模才是硬约束。）
#
# 用法：bash tests/check_size.sh
# 退出码：0 全部通过；1 有文件超限。
set -u

cd "$(dirname "$0")/.." || exit 2

FILE_LIMIT=1200
FUNC_LIMIT=300

# R60+：结果缓存（key = 全部被检查文件的 path+size+mtime 集合指纹）。
# 命中时直接回放上次输出/退出码（~0.1s）；CHECK_SIZE_NO_CACHE=1 强制重跑。
CACHE_DIR=${CHECK_SIZE_CACHE_DIR:-build/checkall/size-cache}
if [ "${CHECK_SIZE_INNER:-0}" != "1" ] && [ "${CHECK_SIZE_NO_CACHE:-0}" != "1" ]; then
    key=$({ find src selfhost include tools docs -type f \
              \( -name '*.cpp' -o -name '*.h' -o -name '*.py' -o -name '*.def' -o -name '*.md' \) \
              -printf '%p %s %T@\n' 2>/dev/null | sort; } | sha256sum | cut -d' ' -f1)
    cf="$CACHE_DIR/$key"
    if [ -f "$cf.out" ]; then
        cat "$cf.out"
        exit "$(cat "$cf.rc")"
    fi
    if mkdir -p "$CACHE_DIR" 2>/dev/null; then
        tmp=$(mktemp "$CACHE_DIR/tmp.XXXXXX")
        set +e
        CHECK_SIZE_INNER=1 bash "${BASH_SOURCE[0]}" > "$tmp" 2>&1
        rc=$?
        set -e
        cat "$tmp"
        cp "$tmp" "$cf.out" 2>/dev/null || true
        printf '%s\n' "$rc" > "$cf.rc" 2>/dev/null || true
        rm -f "$tmp"
        exit "$rc"
    fi
fi

# 仍待拆分的大文件。当前为空：所有源文件都已拆到 1200 行以内。
# 这个清单只能删不能加；新增文件超过上限时必须拆分，不要登记进来。
ALLOW_FILES=""
# R34 已拆 src/opt/intloop_bce.cpp：2715 行按职责拆成 intloop_bce.cpp /
# intloop_bce_ilv.cpp / intloop_bce_guard.cpp + intloop_bce_detail.h（全部 ≤1200 行），
# 清单清空（只能删不能加）。vect_planner_loop.cpp 已在 R5 同规则拆出。

is_allowed() {
    case "
$ALLOW_FILES
" in
        *"
$1
"*) return 0 ;;
        *) return 1 ;;
    esac
}

fail=0

echo "== 文件行数（硬限制 ${FILE_LIMIT}；src/*.cpp/*.h + selfhost/*.py）=="
# R43：selfhost/*.py 与 src/ 同规则（1200 行硬限）。拆分段按原行序纯文本切片，
# 顺序契约见各文件头 R43-SPLIT-HEADER + tools/selfhost_manifest.py。
for f in $(find src -type f \( -name '*.cpp' -o -name '*.h' \)) $(find selfhost -type f -name '*.py'); do
    [ -e "$f" ] || continue
    n=$(wc -l < "$f")
    if [ "$n" -gt "$FILE_LIMIT" ]; then
        if is_allowed "$f"; then
            echo "  允许  $f  $n 行"
        else
            echo "  超限  $f  $n 行（> ${FILE_LIMIT}）"
            fail=1
        fi
    fi
done

echo
echo "== 函数行数（仅警告，> ${FUNC_LIMIT}）=="
# 只认从第 1 列开始、以 '{' 结尾的定义（顶层函数/类/结构体），
# 用花括号配平算长度；字符串里的花括号先剥掉。
warned=0
for f in $(find src -type f \( -name '*.cpp' -o -name '*.h' \)); do
    [ -e "$f" ] || continue
    out=$(awk -v limit="$FUNC_LIMIT" '
        BEGIN { depth = 0; start = 0; name = "" }
        {
            line = $0
            gsub(/"[^"]*"/, "", line)
            # namespace 不是函数：整行跳过，避免把整个文件算成一个函数。
            if (line ~ /^namespace[ \t]/ || line ~ /^\}[ \t]*\/\/[ \t]*namespace/)
                next
            if (depth == 0 && line ~ /^[A-Za-z_].*\{[ \t]*$/) {
                start = NR
                name = $0
                sub(/[ \t]*\{[ \t]*$/, "", name)
            }
            opens = gsub(/\{/, "{", line)
            closes = gsub(/\}/, "}", line)
            depth += opens - closes
            if (start > 0 && depth == 0) {
                len = NR - start + 1
                if (len > limit)
                    printf "  警告  %s:%d  %d 行  %s\n", FILENAME, start, len, name
                start = 0
            }
        }
    ' "$f")
    if [ -n "$out" ]; then
        echo "$out"
        warned=1
    fi
done
[ "$warned" -eq 0 ] && echo "  （无）"

echo
if [ "$fail" -ne 0 ]; then
    echo "结果：文件规模超限。请拆分，或把确实需要保留的文件登记到 ALLOW_FILES。"
    exit 1
fi

# 生成物一致性：rtfn_names.h 由 src/ir/rtfn.def 生成，漂移就地拦住。
if ! python3 "$(dirname "$0")/../tools/gen_rtfn.py" --check-enum >/dev/null 2>&1; then
    echo "结果：src/ir/rtfn.h 的枚举与 src/ir/rtfn.def 不一致（顺序必须完全一致）。"
    exit 1
fi
if ! python3 "$(dirname "$0")/../tools/gen_rtfn.py" --check-runtime >/dev/null 2>&1; then
    echo "结果：rtfn.def 的符号在 runtime/ 里找不到定义。"
    exit 1
fi
if ! python3 "$(dirname "$0")/../tools/gen_rtfn.py" --check-groups >/dev/null 2>&1; then
    echo "结果：src/ir/rtfn.def 的参数编组与 backend/call_rt.cpp 不一致。"
    exit 1
fi
if ! python3 "$(dirname "$0")/../tools/gen_rtfn.py" --check >/dev/null 2>&1; then
    echo "结果：src/ir/rtfn_names.h 与 src/ir/rtfn.def 不一致（运行 tools/gen_rtfn.py 重新生成）。"
    exit 1
fi

# 位置 ABI（P0-5）：src/ir/ops.h 的 enum class StrOp 序号就是 lower 传给
# runtime/rt_str.c pa_str_method 的操作码，C 侧按 `case N:` 分派；两侧错位
# 只会静默调错方法。已知例外（33=Decode）在 tools/check_str_ops.py 里显式
# 登记并附证据，出现新的不一致必须失败，不允许静默放过。
if ! python3 "$(dirname "$0")/../tools/check_str_ops.py" >/tmp/pya_str_ops.log 2>&1; then
    echo "结果：StrOp 枚举序号与 pa_str_method 的 case 编号不一致："
    head -10 /tmp/pya_str_ops.log
    exit 1
fi

# 分层依赖：模块只允许向上依赖（common <- syntax <- typecheck <- lower <- opt <- backend <- driver）。
if ! bash "$(dirname "$0")/../tools/check_layers.sh" >/dev/null 2>&1; then
    echo "结果：分层依赖检查失败（运行 tools/check_layers.sh 看详情）。"
    exit 1
fi

# 文档相对链接：docs/ 下的 [x](path) 必须指向真实文件（archive 归档除外）。
# 这一项防的是「源码搬迁后文档没跟上」——审计 B2 就是这么来的 8 处坏引用。
if ! python3 "$(dirname "$0")/../tools/check_docs_links.py" >/tmp/pya_docs_links.log 2>&1; then
    echo "结果：文档链接检查失败（详见 /tmp/pya_docs_links.log）"
    exit 1
fi


# std::format 用点收敛（0.730）：任何 TU 只要出现一次 std::format 调用，就会实例化并
# -O3 优化整套 <format> 机器（实测每 TU +3.5 s）。项目统一走 common/pa_format.h 的
# pa_format；只有 helper 实现 TU 允许直接 include <format>。
if grep -rn --include='*.cpp' --include='*.h' 'std::format(' src | grep -v 'common/pa_format.h' >/tmp/pya_stdformat.log 2>&1; then
    echo "结果：src/ 里仍有 std::format 调用（改用 common/pa_format.h 的 pa_format）："
    head -5 /tmp/pya_stdformat.log
    exit 1
fi
if grep -rn --include='*.cpp' --include='*.h' '#include <format>' src | grep -v 'common/pa_format.cpp' >/tmp/pya_format_inc.log 2>&1; then
    echo "结果：只有 common/pa_format.cpp 允许 include <format>："
    head -5 /tmp/pya_format_inc.log
    exit 1
fi


# 0.731 头文件卫生：中心头不允许无使用地重新引入重模板头（见 docs/compile-speed.md §12）。
# 确有正文使用需求时：先更新下面清单/本节说明理由，再把 include 加回去；不要靠中心头传递 include。
check_heavy() {  # check_heavy <file> <禁止重新引入的头（| 分隔）>
    local f=$1 bad=$2
    if [ ! -f "$f" ]; then return 0; fi
    if grep -nE "^#include <($bad)>" "$f" >/tmp/pya_heavy_hdr.log 2>&1; then
        echo "结果：$f 重新引入了重模板头（见 docs/compile-speed.md §12）："
        cat /tmp/pya_heavy_hdr.log
        exit 1
    fi
}
check_heavy src/syntax/parser.h 'optional'
check_heavy src/backend/impl.h 'algorithm|charconv|chrono|cstring|functional|initializer_list|queue|unordered_map'
check_heavy src/backend/live_interval.h 'algorithm'
check_heavy src/typecheck/typecheck.h 'functional|ranges'
check_heavy src/typecheck/types.h 'algorithm|ranges'
check_heavy src/lower/impl.h 'algorithm|cstdlib|limits|set'  # R9：正文无算法符号使用，57 个 lower TU 的 <algorithm> 唯一提供者（§14）
check_heavy src/common/ast.h 'variant'
check_heavy src/cimport/pydecl.h 'cmath|cstdio|cstdlib'
check_heavy src/ir/module.h 'expected|functional'  # R10：编解码拆到 ir/module_io.h（扇入 134）

# 结构预算（P1）：头文件传递扇入 + 类方法/字段数。预算只降不升，口径与当前值
# 写在 tools/check_structure.py 文件头；超限会打印 当前值/预算 并 exit 1。
if ! python3 "$(dirname "$0")/../tools/check_structure.py" >/tmp/pya_structure.log 2>&1; then
    echo "结果：结构预算超限（详见 /tmp/pya_structure.log）："
    grep '超限' /tmp/pya_structure.log | head -10
    exit 1
fi

# opt pass 顺序契约（P1）：src/opt/opt.cpp 的 opt_stats_run 注册顺序必须与顶部契约表
# 和 tools/check_pass_order.py 的 EXPECTED 一致；新增 pass 未登记在这里拦住。
if ! python3 "$(dirname "$0")/../tools/check_pass_order.py" >/tmp/pya_pass_order.log 2>&1; then
    echo "结果：opt pass 顺序契约失败（详见 /tmp/pya_pass_order.log）："
    head -5 /tmp/pya_pass_order.log
    exit 1
fi

# 文档数字校验（P1）：docs/arch/00-overview.md 的「现状」数字必须与仓库一致
# （cpp 数、短 cpp 数、pass 数、typecheck.h 传递扇入）。
if ! python3 "$(dirname "$0")/../tools/check_doc_numbers.py" >/tmp/pya_doc_numbers.log 2>&1; then
    echo "结果：文档数字校验失败（详见 /tmp/pya_doc_numbers.log）："
    head -5 /tmp/pya_doc_numbers.log
    exit 1
fi

# 配置注册表（P1）：src 的 PYADAMAS_* 必须全部登记；affects_codegen 的必须进缓存键。
# 详见 docs/config-registry.md 与 tools/config_registry.def。
if ! python3 "$(dirname "$0")/../tools/check_config_registry.py" --strict >/tmp/pya_config_registry.log 2>&1; then
    echo "结果：配置注册表校验失败（详见 /tmp/pya_config_registry.log）："
    head -5 /tmp/pya_config_registry.log
    exit 1
fi

echo "结果：文件规模检查通过。"
