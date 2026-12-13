#!/usr/bin/env bash
# tools/make_release.sh —— 打一个可迁移的发布包：bin/pyadamas + stdlib/ + 文档。
#
# 用法：bash tools/make_release.sh [构建目录] [--with-selfhost[=DIR]]
#   默认构建目录 build/lead；产物写到 dist/pyadamas-<version>-linux-x86_64.tar.gz。
#   --with-selfhost[=DIR]（R72）：打「自举切换」双前端布局 —— bin/pyadamas 是自举薄驱动
#   （自举优先 + 自动回退 C++ stage0），另带 bin/pyadamas-selfhost / bin/pyadamas-stage0 /
#   bin/rt.o / manifest.json；DIR 默认 build/selfhost-switch/artifacts
#   （tools/selfhost_switch.sh --build 的产物）。等价环境变量：
#   PYADAMAS_RELEASE_SELFHOST=1 / PYADAMAS_RELEASE_SELFHOST_DIR=DIR。
#   回退：去掉 --with-selfhost 即恢复单 C++ 二进制布局（发布链无副作用）。
#
# **产物不进版本库**（dist/ 已 gitignore）：发布包体积大且随每次发版变化，
# 放 GitHub Releases 当资产，别提交进仓库 —— 否则每个 clone 都要拖一份历史二进制。
#
# 为什么带 stdlib：编译器运行时要按模块表加载 stdlib/ 下的 .py 与 sigs/*.pysig；
# 二进制里的编译期路径只对开发机有效。运行期解析顺序（src/driver/util.cpp）：
#   PYADAMAS_STDLIB 环境变量 → 编译期路径（存在时）→ <exe>/stdlib → <exe>/../stdlib
#   → <exe>/../share/pyadamas/stdlib。所以发布包用 bin/ + stdlib/ 的布局即可自洽。
set -euo pipefail
cd "$(dirname "$0")/.."
BUILD=build/lead
WITH_SELFHOST=0
SELFHOST_DIR=build/selfhost-switch/artifacts
for arg in "$@"; do
  case "$arg" in
    --with-selfhost) WITH_SELFHOST=1 ;;
    --with-selfhost=*) WITH_SELFHOST=1; SELFHOST_DIR=${arg#--with-selfhost=} ;;
    -h|--help) sed -n "2,12p" "$0" | sed "s/^# \{0,1\}//"; exit 0 ;;
    -*) echo "unknown option: $arg" >&2; exit 2 ;;
    *) BUILD=$arg ;;
  esac
done
[ "${PYADAMAS_RELEASE_SELFHOST:-0}" = "1" ] && WITH_SELFHOST=1
[ -n "${PYADAMAS_RELEASE_SELFHOST_DIR:-}" ] && SELFHOST_DIR=$PYADAMAS_RELEASE_SELFHOST_DIR
PA="$BUILD/pyadamas"
[ -x "$PA" ] || { echo "找不到编译器：$PA（先构建）" >&2; exit 2; }

VER=$("$PA" deps --json /dev/stdin <<< 'x = 1' 2>/dev/null | grep -o '"version": "[^"]*"' | head -1 | cut -d'"' -f4)
[ -n "$VER" ] || { echo "取版本号失败" >&2; exit 2; }
NAME="pyadamas-$VER-linux-x86_64"
DIST=dist
SH_BIN=""
if [ "$WITH_SELFHOST" = "1" ]; then
  case "$SELFHOST_DIR" in /*) ;; *) SELFHOST_DIR="$PWD/$SELFHOST_DIR" ;; esac
  for f in bin/pyadamas bin/pyadamas-selfhost bin/pyadamas-stage0 bin/rt.o manifest.json; do
    [ -e "$SELFHOST_DIR/$f" ] || { echo "自举切换布局缺少 $f：$SELFHOST_DIR（先 bash tools/selfhost_switch.sh --build）" >&2; exit 2; }
  done
  SH_BIN="$SELFHOST_DIR/bin"
fi
STAGE=$(mktemp -d)
OUT="$DIST/$NAME.tar.gz"
mkdir -p "$DIST" "$STAGE/$NAME/bin"
if [ "$WITH_SELFHOST" = "1" ]; then
  cp "$SH_BIN/pyadamas" "$STAGE/$NAME/bin/pyadamas"
  cp "$SH_BIN/pyadamas-selfhost" "$STAGE/$NAME/bin/pyadamas-selfhost"
  cp "$SH_BIN/pyadamas-stage0" "$STAGE/$NAME/bin/pyadamas-stage0"
  cp "$SH_BIN/rt.o" "$STAGE/$NAME/bin/rt.o"
  chmod +x "$STAGE/$NAME/bin/pyadamas" "$STAGE/$NAME/bin/pyadamas-selfhost" "$STAGE/$NAME/bin/pyadamas-stage0"
else
  cp "$PA" "$STAGE/$NAME/bin/pyadamas"
fi
mkdir -p "$STAGE/$NAME/stdlib"
tar -C stdlib --exclude='__pycache__' -cf - . | tar -C "$STAGE/$NAME/stdlib" -xf -
cp README.md LICENSE NOTICE "$STAGE/$NAME/" 2>/dev/null || true
cat > "$STAGE/$NAME/RELEASE.txt" <<EOF
pyadamas $VER (linux-x86_64)

这是一个自包含的编译器包：bin/pyadamas + stdlib/（运行时从可执行文件旁边找 stdlib）。

用法：
  ./bin/pyadamas run hello.py
  ./bin/pyadamas build -O2 -o hello hello.py && ./hello
  ./bin/pyadamas check example.py

依赖：x86-64 Linux、glibc（本包在 Debian 13 / glibc 2.41 上构建）、binutils 的 as/ld。
stdlib 定位顺序：PYADAMAS_STDLIB 环境变量 → 编译期路径 → <exe>/stdlib → <exe>/../stdlib
→ <exe>/../share/pyadamas/stdlib。
EOF
if [ "$WITH_SELFHOST" = "1" ]; then
cat >> "$STAGE/$NAME/RELEASE.txt" <<EOF

本包是 R72「自举切换」双前端布局：
  bin/pyadamas            自举薄驱动（默认先走自举编译器；不支持/拒绝/等价性闸不一致时自动回退）
  bin/pyadamas-selfhost   自举二进制（C++ stage0 -O2 从 L5 拼合源构建）
  bin/pyadamas-stage0     C++ stage0（回退二进制；也是下次构建自举二进制的种子）
  bin/rt.o                自举产物链接用运行期对象
  manifest.json           stage0/L5/seed sha、构建命令、验收记录

自举路径支持 build/run/asm 的 -O0 与 -O2（默认 -O2）、check；deps 等 mode 自动走 stage0。
回退与闸门：PYADAMAS_NO_FALLBACK=1 关闭自动回退；PYADAMAS_FORCE_STAGE0=1 强制 stage0；
  PYADAMAS_SELFHOST_UNGATED=1 关闭「自举 asm vs stage0 同档契约 env 逐字节」等价性闸。
注意：stage0 回退二进制沿用其编译期 rt.o 绝对路径（C++ 构建链既有行为）；本包在构建机上
  回退完整可用；自举路径只用包内 bin/rt.o，可跨机运行（被自举接受的程序）。
EOF
fi
if [ "$WITH_SELFHOST" = "1" ]; then
  python3 - "$SELFHOST_DIR/manifest.json" "$STAGE/$NAME/manifest.json" "$VER" "$NAME" <<PY
import datetime, json, sys

src, dst, ver, name = sys.argv[1:5]
m = json.load(open(src, encoding="utf-8"))
m["release"] = {
    "name": name,
    "version": ver,
    "built_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
    "frontend": "selfhost-wrapper + stage0 fallback",
}
with open(dst, "w", encoding="utf-8") as f:
    json.dump(m, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
print("发布 manifest: " + dst)
PY
fi
tar -C "$STAGE" -czf "$OUT" "$NAME"
( cd "$DIST" && sha256sum "$NAME.tar.gz" > "$NAME.tar.gz.sha256" )
# 自检：解包到临时目录、不设任何环境变量、换个 cwd 跑一个用到 stdlib 的程序。
T=$(mktemp -d)
tar -C "$T" -xf "$OUT"
cat > "$T/smoke.py" <<'PY'
import sys, os, re, json, time
print('smoke', re.subn('a', 'X', 'banana'), json.dumps({'k': 1}), time.localtime(0).tm_year)
PY
( cd /tmp && "$T/$NAME/bin/pyadamas" run "$T/smoke.py" > "$T/out" 2>&1 ) || { echo "发布包自检失败" >&2; cat "$T/out"; exit 1; }
echo "自检输出: $(cat "$T/out")"
if [ "$WITH_SELFHOST" = "1" ]; then
  # 双前端自检：版本/回退 deps；-O0 与默认 -O2 各跑一个无 import 程序（自举路径的典型形态）。
  cat > "$T/smoke_sh.py" <<PY
def fact(n: int) -> int:
    if n <= 1:
        return 1
    return n * fact(n - 1)

print("selfhost", fact(6), "ok")
PY
  ( cd /tmp && "$T/$NAME/bin/pyadamas" --version ) > "$T/ver" 2>&1 || { echo "自举包 --version 自检失败" >&2; cat "$T/ver"; exit 1; }
  echo "版本: $(head -1 "$T/ver")"
  ( cd /tmp && echo "x = 1" | "$T/$NAME/bin/pyadamas" deps --json /dev/stdin > "$T/deps.json" 2> "$T/deps.err" ) \
    || { echo "自举包 deps（回退 stage0）自检失败" >&2; cat "$T/deps.err"; exit 1; }
  grep -q "pyadamas-deps" "$T/deps.json" || { echo "自举包 deps 输出异常" >&2; cat "$T/deps.json"; exit 1; }
  ( cd /tmp && "$T/$NAME/bin/pyadamas" run -O0 "$T/smoke_sh.py" > "$T/out0" 2> "$T/err0" ) \
    || { echo "自举包 run -O0 自检失败" >&2; cat "$T/err0"; exit 1; }
  ( cd /tmp && python3 "$T/smoke_sh.py" > "$T/py0" 2>&1 )
  cmp -s "$T/out0" "$T/py0" || { echo "自举包 run -O0 输出 != CPython" >&2; diff "$T/py0" "$T/out0" | head -6; exit 1; }
  ( cd /tmp && "$T/$NAME/bin/pyadamas" run "$T/smoke_sh.py" > "$T/out2" 2> "$T/err2" ) \
    || { echo "自举包 run（默认 -O2）自检失败" >&2; cat "$T/err2"; exit 1; }
  cmp -s "$T/out2" "$T/py0" || { echo "自举包 run（默认 -O2）输出 != CPython" >&2; diff "$T/py0" "$T/out2" | head -6; exit 1; }
  echo "自举路径(-O0)自检: OK（输出 == CPython；默认 -O2 亦等）"
fi
rm -rf "$T" "$STAGE"
echo "产物: $OUT（$(du -h "$OUT" | cut -f1)）"
if [ "$WITH_SELFHOST" = "1" ]; then
  echo "前端: 自举薄驱动（bin/pyadamas）+ 回退 C++ stage0（bin/pyadamas-stage0）"
fi
echo "校验: $OUT.sha256"