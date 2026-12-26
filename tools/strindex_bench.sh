#!/usr/bin/env bash
# strindex_bench.sh -- non-ASCII str indexing/slicing performance regression (lazy code-point boundary index).
#
# Background: s[i] on non-ASCII strings used to rescan from byte 0 every time (O(i)), degrading sequential
# access on large files to O(n^2). This script generates a corpus of "mostly ASCII + a few multibyte chars"
# (default 581422 bytes, mimicking the shape of CPython pydoc_data/topics.py), runs a pa program doing
# sequential sum, pseudo-random index sum, and slice sum, and reports wall time and peak RSS.
#
# Usage:
#   tools/strindex_bench.sh                 # synthesize a 581422-byte corpus
#   tools/strindex_bench.sh --size 131072   # specify byte count (for slope comparison)
#   tools/strindex_bench.sh --corpus FILE   # use a real file
#   tools/strindex_bench.sh --flag-off      # PYADAMAS_STR_CP_INDEX=0 (old strategy, expected slower)
# Environment:
#   PYADAMAS=<compiler>     default <repo>/build/lead/pyadamas
#   PYADAMAS_BENCH_OUT=<dir>  output dir (default mktemp -d)
# Exit codes: 0 = finished (look at numbers, not absolute thresholds); 2 = argument/build error.
set -uo pipefail

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PYADAMAS=${PYADAMAS:-$ROOT/build/lead/pyadamas}
SIZE=581422
CORPUS=""
FLAG_OFF=0
while [ $# -gt 0 ]; do
  case "$1" in
    --size) SIZE=${2:?}; shift 2 ;;
    --corpus) CORPUS=${2:?}; shift 2 ;;
    --flag-off) FLAG_OFF=1; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
done
[ -x "$PYADAMAS" ] || { echo "error: 编译器不存在: $PYADAMAS" >&2; exit 2; }
OUT=${PYADAMAS_BENCH_OUT:-$(mktemp -d)}
mkdir -p "$OUT"

if [ -z "$CORPUS" ]; then
  CORPUS=$OUT/corpus.py
  python3 - "$CORPUS" "$SIZE" <<'PY'
import sys
path, size = sys.argv[1], int(sys.argv[2])
# Same shape as topics.py: mostly ASCII, a few 1/2/3-byte UTF-8 characters.
filler = 'The quick brown fox jumps over the lazy dog. 0123456789\n'
extras = ['\u00e9', '\u4e2d', '\u03b2', '\U0001f600']
buf = []
n = 0
i = 0
while n < size:
    if i % 233 == 0:
        ch = extras[(i // 233) % len(extras)]
    else:
        ch = filler[i % len(filler)]
    buf.append(ch)
    n += len(ch.encode())
    i += 1
open(path, 'w', encoding='utf-8', newline='').write(''.join(buf))
PY
fi

cat > "$OUT/bench.py" <<'PY'
import sys

M = 1000000007


def main() -> None:
    f = open(sys.argv[1], "r", encoding="utf-8", newline="")
    s: str = f.read()
    f.close()
    n: int = len(s)
    print("meta", n, len(s.encode()))
    h: int = 0
    i: int = 0
    while i < n:
        h = (h * 131 + ord(s[i])) % M
        i += 1
    print("seq_checksum", h)
    r: int = 0
    k: int = 0
    while k < n // 4:
        idx: int = (k * 7919) % n
        r = (r * 131 + ord(s[idx])) % M
        k += 1
    print("rand_checksum", r)
    g: int = 0
    j: int = 0
    while j < n:
        part: str = s[j:j + 3]
        g = (g * 131 + len(part)) % M
        m: int = 0
        while m < len(part):
            g = (g * 131 + ord(part[m])) % M
            m += 1
        j += 5
    print("slice_checksum", g)


main()
PY

"$PYADAMAS" build -O2 "$OUT/bench.py" -o "$OUT/bench" >/dev/null 2>&1 || {
  echo "error: pa 程序构建失败" >&2; exit 2; }
echo "corpus: $CORPUS ($(wc -c < "$CORPUS") bytes)"
echo "compiler: $PYADAMAS"
[ "$FLAG_OFF" = 1 ] && echo "flag: PYADAMAS_STR_CP_INDEX=0 (旧策略)" || echo "flag: PYADAMAS_STR_CP_INDEX 默认（开）"
RUN=(env)
[ "$FLAG_OFF" = 1 ] && RUN+=(PYADAMAS_STR_CP_INDEX=0)
if command -v /usr/bin/time >/dev/null 2>&1; then
  "${RUN[@]}" /usr/bin/time -f 'wall=%e s maxrss=%M KB' "$OUT/bench" "$CORPUS"
else
  t0=$(date +%s%N); "${RUN[@]}" "$OUT/bench" "$CORPUS"; t1=$(date +%s%N)
  echo "wall=$(( (t1 - t0) / 1000000 )) ms"
fi