#!/usr/bin/env bash
# Differential test: the same source must produce identical output under -O0 / -O2.
# Purpose: catch silent optimization bugs (wild pointers, OOB, wrong values) immediately.
#
# Parallelism: defaults to nproc jobs; measured 440 cases at 48-way take about 30s.
# Cases that report DIFF/BUILDFAIL on the first pass are rerun serially once (timeout 20s -> 90s):
# a consistent rerun counts as flake and is listed separately, not as a failure -- real diffs are deterministic.
#   PYADAMAS_TEST_JOBS=8 bash tools/difftest.sh
#   PYADAMAS_TEST_FILTER='3[0-4]*' bash tools/difftest.sh   # only matching cases
set -u
ROOT=$(cd "$(dirname "$0")/.." && pwd)
cd "$ROOT" || exit 1
PY=${1:-build/dev/pyadamas}
JOBS=${PYADAMAS_TEST_JOBS:-$(nproc 2>/dev/null || echo 4)}
FILTER=${PYADAMAS_TEST_FILTER:-}
TEST_LIST=${PYADAMAS_TEST_LIST:-}   # quick gate list

match() {
    [ -z "$FILTER" ] && return 0
    case "$(basename "$1")" in
        $FILTER) return 0 ;;
        *) return 1 ;;
    esac
}

# quick gate subset (tests/gate/quick.list, same contract as run_tests.sh).
match_quick() {
    match "$1" || return 1
    [ -z "$TEST_LIST" ] && return 0
    local base hit=1 pat
    base=$(basename "$1")
    while IFS= read -r pat; do
        case "$pat" in ''|'#'*) continue ;; esac
        case "$base" in $pat) hit=0; break ;; esac
    done < "$TEST_LIST"
    return $hit
}

# Each case gets its own temp directory: parallel runs must not share /tmp/dt0 or /tmp/dt2.
WORK=$(mktemp -d)
trap 'rm -rf "$WORK"' EXIT

# Per-case check: compile once at O0 and O2, run each once, compare stdout and exit code.
# One line per case on stdout:
#   OK<TAB>name                         both built, both ran, output and exit code match
#   DIFF<TAB>name<TAB>detail            both built, runtime results differ
#   BUILDFAIL<TAB>name<TAB>detail       at least one side failed to build
# Build and run exit codes are recorded separately: the old `build && run` chain reported empty output
# and exit code 1 on both sides when both builds failed, which was misread as a match (false green; see
# the parallelism section of docs/development/testing.md; a movzbq register bug once left difftest 193/0 all green
# while the suite dropped from 211 to 189).
run_one() {
    local f=$1 idx=$2
    local name
    name=$(basename "$f" .py)
    local d="$WORK/$idx"
    mkdir -p "$d"
    local out0 out2 rc0 rc2 extra b0 b2 tmo
    # Relax the timeout for serial retries (DT_TIMEOUT=90): the 20s parallel timeout is the main source of fake DIFFs.
    tmo=${DT_TIMEOUT:-20}
    # Per-case compile switch (same contract as tests/run_tests.sh): when the file header declares
    # `# pyadamas: type-tags`, compile with PYADAMAS_TYPE_TAGS=1.
    extra=""
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: type-tags'; then
        extra="PYADAMAS_TYPE_TAGS=1"
    fi
    # Language gaps (same contract as run_tests.sh).
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: lang-gaps'; then
        extra="PYADAMAS_LANG_GAPS=1"
    fi
    # Option A step 2 (raise jumps straight to LP, off by default): enabled explicitly by semantic parity cases.
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: exc-direct'; then
        extra="$extra PYADAMAS_EXC_DIRECT=1"
    fi
    # Virtual-call devirtualization (off by default): -O0 skips optimize_ir (old path) while -O2 runs
    # the new pass; outputs must match -- silent bugs in this pass are mainly caught here.
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: vdevirt'; then
        extra="$extra PYADAMAS_DEVIRT_VCALL=1"
    fi
    # Guarded direct call (off by default): -O0 skips optimize_ir (plain vcall), -O2 runs annotation
    # + guard emission; outputs must match -- silent bugs in the guard chain are mainly caught here.
    if sed -n '1,8p' "$f" | grep -q '^# pyadamas: devirt-guard'; then
        extra="$extra PYADAMAS_DEVIRT_GUARD=1"
    fi
    env $extra timeout -s KILL "$tmo" "$PY" build -O0 -o "$d/o0" "$f" >/dev/null 2>"$d/b0"
    b0=$?
    env $extra timeout -s KILL "$tmo" "$PY" build -O2 -o "$d/o2" "$f" >/dev/null 2>"$d/b2"
    b2=$?
    if [ $b0 -ne 0 ] || [ $b2 -ne 0 ]; then
        printf 'BUILDFAIL\t%s\tO0 build rc=%s: %s\tO2 build rc=%s: %s\n' "$name" \
            "$b0" "$(head -1 "$d/b0" | tr -d '\t')" "$b2" "$(head -1 "$d/b2" | tr -d '\t')"
        return
    fi
    out0=$(timeout -s KILL "$tmo" "$d/o0" 2>&1)
    rc0=$?
    out2=$(timeout -s KILL "$tmo" "$d/o2" 2>&1)
    rc2=$?
    if [ "$out0" != "$out2" ] || [ $rc0 -ne $rc2 ]; then
        printf 'DIFF\t%s\tO0 rc=%s: %s\tO2 rc=%s: %s\n' "$name" "$rc0" \
            "$(printf '%s' "$out0" | head -2 | tr '\n' ' ')" "$rc2" \
            "$(printf '%s' "$out2" | head -2 | tr '\n' ' ')"
    else
        printf 'OK\t%s\n' "$name"
    fi
}
export -f run_one
export PY WORK

# Collect cases (skip f<digit> negative groups and non-matching filters).
LIST=$WORK/list.txt
: > "$LIST"
i=0
for f in tests/run/*.py; do
    name=$(basename "$f" .py)
    # f<digit>*: legacy negative-group naming (expected to fail compilation; real negatives live in
    # tests/fail/, this is only defensive). Do not match f* blindly: new cases are unnumbered since
    # 2026-11-25 and descriptive names may start with f (fnmatch_anchor was skipped once by mistake).
    # 180_codepoint_perf prints wall-clock time, so -O0/-O2 timings naturally differ and it is not
    # suitable for output comparison. 233_json_perf pins correctness only (no timing) and participates.
case "$name" in f[0-9]*) continue ;; 180_codepoint_perf) continue ;; esac
    match_quick "$f" || continue
    i=$((i+1))
    printf '%s\t%s\n' "$i" "$f" >> "$LIST"
done

if [ ! -s "$LIST" ]; then
    echo "差分测试: 0 个用例（filter 无匹配）"
    exit 0
fi

# Run in parallel; xargs -P controls concurrency and passes idx + path per invocation.
RESULTS=$WORK/results.txt
tr '\t' ' ' < "$LIST" | xargs -P "$JOBS" -n 2 bash -c 'run_one "$1" "$0"' > "$RESULTS"

# Serial retry for cases that disagreed on the first pass: real diffs are deterministic and stay DIFF;
# fake DIFFs from the 20s timeout and resource contention vanish with one job and 90s. BUILDFAIL is
# retried too, so environment flakes are not mistaken for regressions.
RETRY=$WORK/retry.txt
: > "$RETRY"
if grep -qE '^(DIFF|BUILDFAIL)' "$RESULTS"; then
    grep -E '^(DIFF|BUILDFAIL)' "$RESULTS" | cut -f2 | sort -u |
    while IFS= read -r name; do
        [ -f "tests/run/$name.py" ] || continue
        DT_TIMEOUT=90 run_one "tests/run/$name.py" "retry-$name" >> "$RETRY"
    done
fi

n=$(wc -l < "$RESULTS")
real=$(grep -cE '^(DIFF|BUILDFAIL)' "$RETRY" || true)
flake=$(grep -c '^OK' "$RETRY" || true)
if [ "$flake" -gt 0 ]; then
    echo "  注意：$flake 个用例首轮不一致、串行复跑一致（疑似并行超时/资源竞争）："
    grep '^OK' "$RETRY" | cut -f2 | sed 's/^/    /'
fi
if [ "$real" -gt 0 ]; then
    grep -E '^(DIFF|BUILDFAIL)' "$RETRY" | while IFS=$'\t' read -r kind name o0 o2; do
        echo "  $kind $name"
        echo "    $o0"
        echo "    $o2"
    done
fi
suffix=""
[ "$flake" -gt 0 ] && suffix="（另有 $flake 个首轮抖动已在复跑中排除）"
echo "差分测试: $n 个用例, $real 个不一致$suffix"
exit $([ "$real" -eq 0 ] && echo 0 || echo 1)
