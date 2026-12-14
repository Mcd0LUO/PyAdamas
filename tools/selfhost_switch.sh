#!/usr/bin/env bash
# tools/selfhost_switch.sh —— 自举编译器切换开关（R72 Phase 1/2：构建 / 安装 / 开关 / 验收 / 回退）
#
# 口径/背景：docs/arch/164-r72-selfhost-switch.md（设计/验收/回滚四层）、
#           docs/arch/162-r71-selfhost-switch-plan.md（切换就绪度）。
# 本脚本**不改**自举编译器行为：自举二进制（seed）由 C++ stage0 从 L5 拼合源构建
# （tools/selfhost_seed.sh），本脚本只负责固定路径装配、开关状态、发布布局与验收。
#
# 动作（一次一个）：
#   --build              用 C++ stage0 从 L5 拼合源生成自举二进制，装配 <root>/artifacts/
#                        （bin/pyadamas 薄驱动 + bin/pyadamas-selfhost + bin/pyadamas-stage0
#                        + bin/rt.o + stdlib/ + manifest.json + sha256sums.txt）；
#                        清空继承的 PYADAMAS_*、固定绝对路径、冷 cache、写 sha 记录。
#   --install DIR        把 artifacts 落成发布布局（bin/pyadamas=wrapper、bin/pyadamas-selfhost、
#                        bin/pyadamas-stage0、bin/rt.o、stdlib/、manifest.json），并做安装后冒烟。
#   --enable [DIR]       在 <root>/ 下维护 current 符号链接 + env 文件（默认指向 <root>/artifacts）。
#   --disable            删 current + env，干净回退到默认 C++ stage0（artifacts 保留）。
#   --status             打印当前模式/链接/二进制 sha/最近验收结论/回退开关。
#   --verify [--quick]   跑验收：canonical -O0 逐字节（默认 572 例）+ e2e/io + tests/run 抽样；
#                        结果写 <root>/verify.json。--quick 为快速子集。
#   --dry-run            只打印计划，不写盘（可与上面任一动作组合）。
#
# 状态目录（默认 <repo>/build/selfhost-switch，可用 --root 覆盖）：
#   seed/                 selfhost_seed.sh 原始产物（L5_full.py/seed/manifest.json）
#   artifacts/            规范布局（--build 生成；--enable 默认指向它）
#   current -> artifacts  启用标记（--enable 创建；--disable 删除）
#   env                   启用环境（source 后 PATH 前置 artifacts/bin 并导出自举路径）
#   verify.json           --verify 验收结果
#   build.log             最近一次 --build 日志
#
# 常用环境变量：
#   PYADAMAS_STAGE0       C++ stage0（默认 build/lead/pyadamas → 主树 build/lead）
#   BOOTSTRAP_RT_O        stage0 rt.o（默认 stage0 同目录 rt.o）
#   PYADAMAS_SWITCH_ROOT  状态目录覆盖
#   PYADAMAS_SWITCH_JOBS  --verify 并行度（默认 8）
#
# 退出码：0 成功；1 验收失败；2 环境/参数/构建错误。
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
STATE_ROOT=${PYADAMAS_SWITCH_ROOT:-$ROOT/build/selfhost-switch}
STAGE0=${PYADAMAS_STAGE0:-}
RT_O=${BOOTSTRAP_RT_O:-}
ACTION=""
DRY_RUN=0
QUICK=0
FORCE=0
JOBS=${PYADAMAS_SWITCH_JOBS:-8}
INSTALL_DIR=""
ENABLE_TARGET=""
SKIP_TESTS_RUN=0
TESTS_RUN_TARGET=""

say() { echo "$*"; }
die() { echo "selfhost_switch: $*" >&2; exit 2; }
warn() { echo "selfhost_switch: $*" >&2; }

usage() {
  cat <<USAGE
tools/selfhost_switch.sh —— 自举编译器切换开关（R72 Phase 1/2）

用法: bash tools/selfhost_switch.sh <动作> [选项]

动作（一次一个）：
  --build                用 C++ stage0 从 L5 拼合源构建自举二进制并装配 artifacts 布局
  --install DIR          落成发布布局（bin/pyadamas=wrapper + bin/pyadamas-stage0 等）
  --enable [DIR]         启用自举（build/selfhost-switch/current -> DIR，默认 artifacts）
  --disable              停用自举（删 current + env；干净回退默认 C++ stage0）
  --status               打印当前模式 / 链接 / sha / 最近验收 / 回退开关
  --verify               验收（canonical -O0 逐字节 + e2e/io + tests/run 抽样）
  -h, --help             帮助

选项：
  --quick                --verify 用快速子集（canonical 48 例 + e2e/io 12 例）
  --jobs N               --verify 并行度（默认 8）
  --root DIR             状态目录（默认 build/selfhost-switch）
  --stage0 PATH          C++ stage0（默认 build/lead/pyadamas）
  --rt-o PATH            stage0 的 rt.o（默认 stage0 同目录）
  --force                --install 目标非空时覆盖（危险；会先删目标目录）
  --no-tests-run         --verify 跳过 tests/run build+run 抽样
  --tests-run-target N   --verify 的 tests/run 抽样目标例数（-O0 取 N、-O2 取 N/2；0=全量）
  --dry-run              只打印计划，不写盘

布局（--install DIR）：
  DIR/bin/pyadamas            薄驱动（自举优先 + 自动回退 C++ stage0）
  DIR/bin/pyadamas-selfhost   自举二进制（seed）
  DIR/bin/pyadamas-stage0     C++ stage0（回退用；同时是下次构建 seed 的种子）
  DIR/bin/rt.o                自举产物链接用的运行期对象
  DIR/stdlib/                 运行期 stdlib（回退 stage0 用）
  DIR/manifest.json           版本/sha/构建命令/验收记录

回滚四层（见文档 §5）：PYADAMAS_FORCE_STAGE0=1 / --disable / 换回 bin/pyadamas-stage0 / revert 提交。
USAGE
}

while [ $# -gt 0 ]; do
  case "$1" in
    --build) ACTION=build; shift ;;
    --install) [ $# -ge 2 ] || die "missing value: --install"; ACTION=install; INSTALL_DIR=$2; shift 2 ;;
    --install=*) ACTION=install; INSTALL_DIR=${1#--install=}; shift ;;
    --enable) ACTION=enable; shift ;;
    --disable) ACTION=disable; shift ;;
    --status) ACTION=status; shift ;;
    --verify) ACTION=verify; shift ;;
    --quick) QUICK=1; shift ;;
    --jobs) [ $# -ge 2 ] || die "missing value: --jobs"; JOBS=$2; shift 2 ;;
    --root) [ $# -ge 2 ] || die "missing value: --root"; STATE_ROOT=$2; shift 2 ;;
    --stage0) [ $# -ge 2 ] || die "missing value: --stage0"; STAGE0=$2; shift 2 ;;
    --rt-o) [ $# -ge 2 ] || die "missing value: --rt-o"; RT_O=$2; shift 2 ;;
    --force) FORCE=1; shift ;;
    --no-tests-run) SKIP_TESTS_RUN=1; shift ;;
    --tests-run-target) [ $# -ge 2 ] || die "missing value: --tests-run-target"; TESTS_RUN_TARGET=$2; shift 2 ;;
    --tests-run-target=*) TESTS_RUN_TARGET=${1#--tests-run-target=}; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1（--help 看用法）" ;;
  esac
done

[ -n "$ACTION" ] || die "缺少动作（--build/--install/--enable/--disable/--status/--verify/--help）"
case "$STATE_ROOT" in /*) ;; *) STATE_ROOT=$ROOT/$STATE_ROOT ;; esac
WRAPPER_SRC=$ROOT/tools/pyadamas_selfhost.sh
VERIFY_PY=$ROOT/tools/selfhost_switch_verify.py
ARTIFACTS=$STATE_ROOT/artifacts
CURRENT=$STATE_ROOT/current
ENVFILE=$STATE_ROOT/env
VERIFY_JSON=$STATE_ROOT/verify.json
SEED_OUT=$STATE_ROOT/seed

resolve_stage0() {
  if [ -z "$STAGE0" ]; then
    if [ -x "$ROOT/build/lead/pyadamas" ]; then
      STAGE0=$ROOT/build/lead/pyadamas
    else
      local common
      common=$(git -C "$ROOT" rev-parse --path-format=absolute --git-common-dir 2>/dev/null || true)
      if [ -n "$common" ] && [ -x "$(cd "$common/.." && pwd)/build/lead/pyadamas" ]; then
        STAGE0="$(cd "$common/.." && pwd)/build/lead/pyadamas"
      fi
    fi
  fi
  case "$STAGE0" in ""|/*) ;; *) STAGE0=$ROOT/$STAGE0 ;; esac
  if [ -z "$RT_O" ] && [ -n "$STAGE0" ]; then RT_O="$(dirname "$STAGE0")/rt.o"; fi
  case "$RT_O" in ""|/*) ;; *) RT_O=$ROOT/$RT_O ;; esac
}

need_tools() {
  local t
  for t in python3 as cc sha256sum tar; do
    command -v "$t" >/dev/null 2>&1 || die "缺少工具: $t"
  done
}

manifest_get() {   # $1=json 文件 $2=python 表达式（d 为 dict）
  python3 - "$1" "$2" <<PY
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
v = eval(sys.argv[2], {"d": d})
print(v if not isinstance(v, float) else ("%.2f" % v))
PY
}

# ==========================================================================
# --build
# ==========================================================================
action_build() {
  resolve_stage0
  [ -n "$STAGE0" ] || die "找不到 C++ stage0（--stage0 / PYADAMAS_STAGE0 / build/lead/pyadamas）"
  [ -x "$STAGE0" ] || die "stage0 不可执行: $STAGE0"
  [ -n "$RT_O" ] && [ -f "$RT_O" ] || die "找不到 rt.o（--rt-o / BOOTSTRAP_RT_O / stage0 同目录）"
  [ -f "$WRAPPER_SRC" ] || die "缺少 tools/pyadamas_selfhost.sh"
  [ -f "$ROOT/tools/selfhost_seed.sh" ] || die "缺少 tools/selfhost_seed.sh"
  if [ "$DRY_RUN" = "1" ]; then
    say "selfhost_switch --build --dry-run（不写盘、不构建）"
    say "  repo        : $ROOT"
    say "  state root  : $STATE_ROOT"
    say "  stage0      : $STAGE0"
    say "  rt.o        : $RT_O"
    say "  seed out    : $SEED_OUT（L5_full.py/seed/manifest.json；冷 cache、清空 PYADAMAS_*）"
    say "  artifacts   : $ARTIFACTS（bin/pyadamas, bin/pyadamas-selfhost, bin/pyadamas-stage0, bin/rt.o, stdlib/, manifest.json）"
    say "  steps       : [1] selfhost_seed.sh --stage0 ... --out $SEED_OUT"
    say "                [2] 装配 artifacts + sha256sums.txt"
    say "                [3] 冒烟（自举 build -O0 + 回退 deps）"
    say "                [4] 写 manifest.json（stage0/L5/seed sha、构建命令、git head）"
    say "  不写盘    : 计划结束"
    return 0
  fi
  need_tools
  mkdir -p "$STATE_ROOT" || die "cannot create state root: $STATE_ROOT"
  local log=$STATE_ROOT/build.log
  say "selfhost_switch --build：C++ stage0 从 L5 拼合源生成自举二进制"
  say "  stage0=$STAGE0"
  say "  rt.o=$RT_O"
  say "  seed=$SEED_OUT"
  say ""
  say "[1/4] selfhost_seed.sh（固定路径 / 清空 PYADAMAS_* / 冷 cache / sha 记录）"
  local t0=$(date +%s)
  if ! bash "$ROOT/tools/selfhost_seed.sh" --stage0 "$STAGE0" --rt-o "$RT_O" --out "$SEED_OUT" > "$log" 2>&1; then
    tail -30 "$log" >&2
    die "seed 构建失败（日志: $log）"
  fi
  local t1=$(date +%s)
  grep -E "L5：|seed：|smoke：|L5 sha256|seed sha256" "$log" | sed "s/^/      /" || true
  say "      seed 链耗时 $((t1 - t0))s"
  say ""
  say "[2/4] 装配 artifacts 布局（$ARTIFACTS）"
  rm -rf "$ARTIFACTS"
  mkdir -p "$ARTIFACTS/bin" "$ARTIFACTS/stdlib" || die "cannot create artifacts"
  cp -f "$SEED_OUT/seed" "$ARTIFACTS/bin/pyadamas-selfhost" || die "copy seed failed"
  cp -f "$STAGE0" "$ARTIFACTS/bin/pyadamas-stage0" || die "copy stage0 failed"
  cp -f "$RT_O" "$ARTIFACTS/bin/rt.o" || die "copy rt.o failed"
  cp -f "$WRAPPER_SRC" "$ARTIFACTS/bin/pyadamas" || die "copy wrapper failed"
  chmod +x "$ARTIFACTS/bin/pyadamas" "$ARTIFACTS/bin/pyadamas-selfhost" "$ARTIFACTS/bin/pyadamas-stage0"
  tar -C "$ROOT/stdlib" --exclude=__pycache__ -cf - . | tar -C "$ARTIFACTS/stdlib" -xf - || die "copy stdlib failed"
  say "      bin/: $(ls "$ARTIFACTS/bin" | tr '\n' ' ')"
  say "      stdlib/: $(find "$ARTIFACTS/stdlib" -name "*.py" | wc -l) 个 .py"
  say ""
  say "[3/4] 冒烟（安装布局 wrapper：自举 build -O0 + 回退 deps）"
  local smoke_src=$ROOT/tests/selfhost/e2e_cases/rec_fact.py
  local smoke_bin=$STATE_ROOT/smoke.bin
  local smoke_err=$STATE_ROOT/smoke.err
  local smoke_ok=1
  if ! "$ARTIFACTS/bin/pyadamas" build -O0 -o "$smoke_bin" "$smoke_src" > /dev/null 2> "$smoke_err"; then
    smoke_ok=0
    warn "自举冒烟 build -O0 失败：$(head -1 "$smoke_err")"
  elif ! "$smoke_bin" > "$STATE_ROOT/smoke.out" 2>&1; then
    smoke_ok=0
    warn "自举产物运行失败（rc!=0）"
  elif ! cmp -s "$STATE_ROOT/smoke.out" <(python3 "$smoke_src") 2>/dev/null; then
    smoke_ok=0
    warn "自举产物 stdout 与 CPython 不一致"
  fi
  if ! echo "x = 1" | "$ARTIFACTS/bin/pyadamas" deps --json /dev/stdin > /dev/null 2> "$STATE_ROOT/smoke.deps.err"; then
    smoke_ok=0
    warn "回退 deps 冒烟失败：$(head -1 "$STATE_ROOT/smoke.deps.err")"
  fi
  if [ "$smoke_ok" = "1" ]; then
    say "      OK（自举 build+run stdout == CPython；deps 回退 stage0 rc=0）"
  fi
  rm -f "$smoke_bin" "$STATE_ROOT/smoke.out" "$STATE_ROOT/smoke.err" "$STATE_ROOT/smoke.deps.err"
  [ "$smoke_ok" = "1" ] || die "冒烟失败：artifacts 已装配但不可用（见上）"
  say ""
  say "[4/4] 写 manifest.json + sha256sums.txt"
  ( cd "$ARTIFACTS" && sha256sum bin/pyadamas bin/pyadamas-selfhost bin/pyadamas-stage0 bin/rt.o > sha256sums.txt ) || die "sha256sums 失败"
  SEED_MANIFEST="$SEED_OUT/manifest.json" ARTIFACTS="$ARTIFACTS" SW_STATE="$STATE_ROOT" \
  REPO="$ROOT" SMOKE_OK="$smoke_ok" \
  python3 - "$ARTIFACTS/manifest.json" <<PY || die "写 manifest 失败"
import datetime, hashlib, json, os, subprocess, sys

out = sys.argv[1]
seed_manifest = json.load(open(os.environ["SEED_MANIFEST"], encoding="utf-8"))
art = os.environ["ARTIFACTS"]


def sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(1 << 20)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def rec(rel, key):
    p = os.path.join(art, rel)
    return {"path": rel, "bytes": os.path.getsize(p), "sha256": sha(p)}


def git(*args):
    try:
        return subprocess.run(["git", "-C", os.environ["REPO"], *args], capture_output=True,
                              text=True).stdout.strip()
    except OSError:
        return ""


l5 = seed_manifest.get("l5") or {}
stage0 = seed_manifest.get("stage0") or {}
rt = seed_manifest.get("rt_o") or {}
seed_src = seed_manifest.get("seed") or {}
head = git("rev-parse", "--short", "HEAD")
dirty = git("status", "--porcelain")
m = {
    "schema": "pyadamas-selfhost-switch/1",
    "tool": "tools/selfhost_switch.sh",
    "docs": "docs/arch/164-r72-selfhost-switch.md",
    "built_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds"),
    "repo_root": os.environ["REPO"],
    "state_root": os.environ["SW_STATE"],
    "artifacts_dir": art,
    "git": {"head": head, "dirty_files": 0 if not dirty else len(dirty.splitlines())},
    "stage0": {"path": stage0.get("path"), "version": stage0.get("version"),
               "bytes": stage0.get("bytes"), "sha256": stage0.get("sha256")},
    "rt_o": {"path": rt.get("path"), "bytes": rt.get("bytes"), "sha256": rt.get("sha256")},
    "l5": {"path": l5.get("path"), "lines": l5.get("lines"),
           "bytes": l5.get("bytes"), "sha256": l5.get("sha256")},
    "seed": dict(rec("bin/pyadamas-selfhost", "seed"), o_level="-O2",
                 source_seed=seed_src.get("path"), source_seed_sha256=seed_src.get("sha256")),
    "wrapper": rec("bin/pyadamas", "wrapper"),
    "artifacts": {"pyadamas": rec("bin/pyadamas", "wrapper").get("sha256"),
                  "pyadamas_selfhost": rec("bin/pyadamas-selfhost", "seed").get("sha256"),
                  "pyadamas_stage0": rec("bin/pyadamas-stage0", "stage0").get("sha256"),
                  "rt_o": rec("bin/rt.o", "rt").get("sha256")},
    "layout": {
        "bin/pyadamas": "wrapper（自举优先 + 自动回退 C++ stage0）",
        "bin/pyadamas-selfhost": "自举二进制（seed = stage0 -O2 编 L5）",
        "bin/pyadamas-stage0": "C++ stage0（回退二进制 + 下次 seed 构建的种子）",
        "bin/rt.o": "自举产物链接用运行期对象（stage0 回退侧仍用其编译期路径）",
        "stdlib/": "运行期 stdlib（stage0 回退侧通过 PYADAMAS_STDLIB 指向它）",
    },
    "fallback": {
        "default": "auto",
        "trigger": "自举缺失/模式或选项不在子集/seed 拒绝/链接失败/可选严格检查不一致",
        "disable_env": "PYADAMAS_NO_FALLBACK=1",
        "force_stage0_env": "PYADAMAS_FORCE_STAGE0=1",
        "gate": "默认原生构建，逐字节对拍仅作诊断；行为对照在交付验收执行",
        "gate_enable_env": "PYADAMAS_SELFHOST_STRICT=1",
        "gate_disable_env": "PYADAMAS_SELFHOST_UNGATED=1",
    },
    "smoke": {"mode": "自举 build -O0 + run == CPython；deps 回退 stage0",
              "ok": os.environ.get("SMOKE_OK") == "1"},
    "commands": {
        "build": "bash tools/selfhost_switch.sh --build [--stage0 PATH]",
        "verify": "bash tools/selfhost_switch.sh --verify [--quick]",
        "install": "bash tools/selfhost_switch.sh --install DIR",
        "enable": "bash tools/selfhost_switch.sh --enable；source build/selfhost-switch/env",
        "disable": "bash tools/selfhost_switch.sh --disable",
        "seed": "bash tools/selfhost_seed.sh --stage0 <stage0> --out <state>/seed",
    },
    "host": {"platform": sys.platform, "machine": os.uname().machine, "nproc": os.cpu_count()},
    "seed_manifest": seed_manifest,
}
tmp = out + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(m, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
os.replace(tmp, out)
print("      manifest: " + out)
PY
  rm -f "$VERIFY_JSON"
  local seed_sha=$(manifest_get "$ARTIFACTS/manifest.json" "d['seed']['sha256']") 2>/dev/null || seed_sha=$(sha256sum "$ARTIFACTS/bin/pyadamas-selfhost" | cut -d" " -f1)
  local seed_bytes=$(wc -c < "$ARTIFACTS/bin/pyadamas-selfhost")
  say ""
  say "RESULT: OK（自举二进制已装配；未启用；默认仍是 C++ stage0）"
  say "  artifacts : $ARTIFACTS"
  say "  seed      : ${seed_sha:0:16}...（${seed_bytes}B，-O2，L5 $(manifest_get "$ARTIFACTS/manifest.json" "d['l5']['lines']" 2>/dev/null || echo "?") 行）"
  say "  下一步    : --verify（验收）→ --enable（切默认前端）→ --install DIR（发布布局）"
}

# ==========================================================================
# --install
# ==========================================================================
action_install() {
  [ -n "$INSTALL_DIR" ] || die "--install 需要目标目录"
  case "$INSTALL_DIR" in /*) ;; *) INSTALL_DIR=$PWD/$INSTALL_DIR ;; esac
  [ -f "$ARTIFACTS/manifest.json" ] || die "artifacts 未构建：先 --build（$ARTIFACTS）"
  case "$INSTALL_DIR" in
    /|"$ROOT"|"$STATE_ROOT"|"$ARTIFACTS") die "--install 拒绝写到 $INSTALL_DIR（保护仓库根/状态目录）" ;;
  esac
  if [ "$DRY_RUN" = "1" ]; then
    say "selfhost_switch --install --dry-run（不写盘）"
    say "  source : $ARTIFACTS"
    say "  target : $INSTALL_DIR"
    say "  layout : bin/pyadamas(wrapper), bin/pyadamas-selfhost, bin/pyadamas-stage0, bin/rt.o, stdlib/, manifest.json"
    say "  冒烟   : target/bin/pyadamas --version / deps（回退）/ run -O0（自举）"
    return 0
  fi
  if [ -e "$INSTALL_DIR" ]; then
    if [ "$FORCE" != "1" ]; then
      if [ -n "$(ls -A "$INSTALL_DIR" 2>/dev/null || true)" ]; then
        die "目标目录非空：$INSTALL_DIR（--force 覆盖）"
      fi
    else
      rm -rf "$INSTALL_DIR" || die "无法清空目标目录: $INSTALL_DIR"
    fi
  fi
  mkdir -p "$INSTALL_DIR" || die "cannot create $INSTALL_DIR"
  cp -a "$ARTIFACTS/." "$INSTALL_DIR/" || die "复制 artifacts 失败"
  python3 - "$INSTALL_DIR/manifest.json" "$INSTALL_DIR" <<PY || die "更新 install manifest 失败"
import datetime, json, sys

jp, target = sys.argv[1], sys.argv[2]
m = json.load(open(jp, encoding="utf-8"))
m["install"] = {"installed_to": target,
                "installed_at": datetime.datetime.now().astimezone().isoformat(timespec="seconds")}
with open(jp, "w", encoding="utf-8") as f:
    json.dump(m, f, ensure_ascii=False, indent=1)
    f.write(chr(10))
print("      manifest: " + jp)
PY
  say ""
  say "[安装后冒烟] $INSTALL_DIR/bin/pyadamas"
  local ok=1
  local ver_out
  ver_out=$("$INSTALL_DIR/bin/pyadamas" --version 2>&1) || ok=0
  say "      --version : $(echo "$ver_out" | head -1)"
  if ! echo "x = 1" | "$INSTALL_DIR/bin/pyadamas" deps --json /dev/stdin > /dev/null 2> "$INSTALL_DIR/.smoke.deps.err"; then
    ok=0; warn "      deps（回退 stage0）失败：$(head -1 "$INSTALL_DIR/.smoke.deps.err")"
  else
    say "      deps      : OK（回退 C++ stage0）"
  fi
  local smoke_src=$ROOT/tests/selfhost/e2e_cases/rec_fact.py
  local smoke_bin=$INSTALL_DIR/.smoke.bin
  if "$INSTALL_DIR/bin/pyadamas" build -O0 -o "$smoke_bin" "$smoke_src" > /dev/null 2> "$INSTALL_DIR/.smoke.err" \
     && "$smoke_bin" > "$INSTALL_DIR/.smoke.out" 2>&1 \
     && cmp -s "$INSTALL_DIR/.smoke.out" <(python3 "$smoke_src"); then
    say "      run -O0   : OK（自举 build+run == CPython）"
  else
    ok=0; warn "      自举 build+run 冒烟失败：$(head -1 "$INSTALL_DIR/.smoke.err" 2>/dev/null)"
  fi
  rm -f "$INSTALL_DIR/.smoke.bin" "$INSTALL_DIR/.smoke.out" "$INSTALL_DIR/.smoke.err" "$INSTALL_DIR/.smoke.deps.err"
  [ "$ok" = "1" ] || die "安装后冒烟失败：$INSTALL_DIR"
  say ""
  say "RESULT: OK（发布布局已落盘：$INSTALL_DIR）"
  say "  用法: $INSTALL_DIR/bin/pyadamas run hello.py          # 默认 -O2：自举路径（编译失败则自动回退）"
  say "        $INSTALL_DIR/bin/pyadamas build -O0 -o hello hello.py"
  say "        PYADAMAS_FORCE_STAGE0=1 $INSTALL_DIR/bin/pyadamas run hello.py   # 强制 C++ stage0"
  say "  manifest: $INSTALL_DIR/manifest.json"
}

# ==========================================================================
# --enable / --disable
# ==========================================================================
action_enable() {
  local target=${ENABLE_TARGET:-$ARTIFACTS}
  case "$target" in /*) ;; *) target=$ROOT/$target ;; esac
  [ -x "$target/bin/pyadamas" ] || die "目标缺少 bin/pyadamas：$target"
  if [ "$DRY_RUN" = "1" ]; then
    say "selfhost_switch --enable --dry-run（不写盘）"
    say "  current : $CURRENT -> $target"
    say "  env     : $ENVFILE（PATH 前置 $target/bin + 导出 PYADAMAS_SELFHOST_BIN/PYADAMAS_STAGE0_BIN/PYADAMAS_RT_O）"
    return 0
  fi
  mkdir -p "$STATE_ROOT" || die "cannot create state root"
  ln -sfn "$target" "$CURRENT" || die "创建 current 链接失败"
  {
    echo "# pyadamas 自举切换环境（tools/selfhost_switch.sh --enable 生成；--disable 删除）"
    echo "# 用法：source $ENVFILE  （PATH 前置 $target/bin，pyadamas 即自举薄驱动）"
    echo "export PYADAMAS_SELFHOST=1"
    echo "export PYADAMAS_SELFHOST_BIN=$target/bin/pyadamas-selfhost"
    echo "export PYADAMAS_STAGE0_BIN=$target/bin/pyadamas-stage0"
    echo "export PYADAMAS_RT_O=$target/bin/rt.o"
    echo "export PYADAMAS_SWITCH_ROOT=$STATE_ROOT"
    echo "export PATH=$target/bin:$PATH"
  } > "$ENVFILE" || die "写 env 失败"
  guard_envfile
  say "RESULT: 已启用自举前端（current -> $target）"
  say "  source $ENVFILE   # 之后 pyadamas = $target/bin/pyadamas"
  say "  直接使用: $CURRENT/bin/pyadamas run hello.py"
  say "  回滚    : bash tools/selfhost_switch.sh --disable"
}

guard_envfile() {
  # 自检：env 文件必须能 source 且 PATH 前置生效（防止写坏文件后用户 source 报错）。
  if ! bash -c ". "$ENVFILE" && command -v pyadamas > /dev/null"; then
    rm -f "$ENVFILE" "$CURRENT"
    die "env 文件自检失败（已回滚 current/env）"
  fi
}

action_disable() {
  if [ "$DRY_RUN" = "1" ]; then
    say "selfhost_switch --disable --dry-run（不写盘）"
    say "  remove : $CURRENT（符号链接）"
    say "  remove : $ENVFILE（环境文件）"
    say "  保留   : $ARTIFACTS（下次 --enable 立即恢复）"
    return 0
  fi
  local changed=0
  if [ -L "$CURRENT" ] || [ -e "$CURRENT" ]; then rm -f "$CURRENT"; changed=1; fi
  if [ -e "$ENVFILE" ]; then rm -f "$ENVFILE"; changed=1; fi
  if [ "$changed" = "1" ]; then
    say "RESULT: 已停用自举前端（current/env 已删除；默认路径回到 C++ stage0）"
  else
    say "RESULT: 自举前端本来就未启用（没有 current/env；默认路径就是 C++ stage0）"
  fi
  say "  artifacts 保留: $ARTIFACTS（--enable 可立即恢复；删除: rm -rf $STATE_ROOT）"
}

# ==========================================================================
# --status
# ==========================================================================
action_status() {
  local enabled=0 target=""
  if [ -L "$CURRENT" ] && [ -x "$CURRENT/bin/pyadamas" ]; then enabled=1; target=$(readlink -f "$CURRENT"); fi
  say "pyadamas 自举切换状态"
  if [ "$enabled" = "1" ]; then
    say "  模式        : 自举（wrapper）+ 自动回退 C++ stage0  [已启用]"
    say "  current     : $CURRENT -> $target"
  else
    say "  模式        : 默认 C++ stage0（自举未启用）"
    if [ -L "$CURRENT" ]; then say "  current     : $CURRENT（链接损坏）"; else say "  current     : 不存在"; fi
  fi
  if [ -f "$ENVFILE" ]; then
    say "  env 文件    : $ENVFILE（source 后 PATH 前置）"
  else
    say "  env 文件    : 不存在"
  fi
  say "  state root  : $STATE_ROOT"
  if [ -f "$ARTIFACTS/manifest.json" ]; then
    local seed_sha=$(manifest_get "$ARTIFACTS/manifest.json" "d['seed']['sha256']" 2>/dev/null || true)
    local stage0_sha=$(manifest_get "$ARTIFACTS/manifest.json" "d['stage0']['sha256']" 2>/dev/null || true)
    local l5_sha=$(manifest_get "$ARTIFACTS/manifest.json" "d['l5']['sha256']" 2>/dev/null || true)
    local built=$(manifest_get "$ARTIFACTS/manifest.json" "d['built_at']" 2>/dev/null || true)
    local disk_seed=$(sha256sum "$ARTIFACTS/bin/pyadamas-selfhost" 2>/dev/null | cut -d" " -f1 || true)
    say "  artifacts   : $ARTIFACTS（built $built）"
    say "  seed        : ${seed_sha:0:16}... $( [ "$seed_sha" = "$disk_seed" ] && echo "(sha 一致)" || echo "(⚠ sha 不一致)")"
    say "  stage0      : ${stage0_sha:0:16}..."
    say "  L5          : ${l5_sha:0:16}..."
    if [ "$enabled" = "1" ]; then
      say "  轻量自检    : $("$target/bin/pyadamas" --version 2>&1 | head -1)"
    fi
  else
    say "  artifacts   : 未构建（先 bash tools/selfhost_switch.sh --build）"
  fi
  if [ -f "$VERIFY_JSON" ]; then
    local vok=$(manifest_get "$VERIFY_JSON" "d['ok']" 2>/dev/null || echo "?")
    local vat=$(manifest_get "$VERIFY_JSON" "d['at']" 2>/dev/null || true)
    say "  最近验收    : $( [ "$vok" = "True" ] && echo PASS || echo "FAIL/未通过" )（$vat）"
    local c0=$(manifest_get "$VERIFY_JSON" "d['results']['canonical_o0']['pass']" 2>/dev/null || true)
    local c0t=$(manifest_get "$VERIFY_JSON" "d['results']['canonical_o0']['total']" 2>/dev/null || true)
    local e2=$(manifest_get "$VERIFY_JSON" "d['results']['e2e_io']['pass']" 2>/dev/null || true)
    local e2t=$(manifest_get "$VERIFY_JSON" "d['results']['e2e_io']['total']" 2>/dev/null || true)
    [ -n "$c0" ] && say "                canonical -O0 $c0/$c0t；e2e/io $e2/$e2t"
  else
    say "  最近验收    : 未跑（--verify）"
  fi
  say "  回退开关    : 默认自动回退；PYADAMAS_NO_FALLBACK=1 关闭回退；PYADAMAS_FORCE_STAGE0=1 强制 stage0"
  say "  汇编对拍    : 可选（PYADAMAS_SELFHOST_STRICT=1）；行为对照由 --verify 执行"
  local broken=0
  if [ "$enabled" = "1" ] && [ ! -x "$target/bin/pyadamas-stage0" ]; then broken=1; say "  ⚠ 回退二进制缺失: $target/bin/pyadamas-stage0"; fi
  if [ -f "$ARTIFACTS/manifest.json" ]; then
    local want=$(manifest_get "$ARTIFACTS/manifest.json" "d['seed']['sha256']" 2>/dev/null || true)
    local got=$(sha256sum "$ARTIFACTS/bin/pyadamas-selfhost" 2>/dev/null | cut -d" " -f1 || true)
    if [ -n "$want" ] && [ -n "$got" ] && [ "$want" != "$got" ]; then broken=1; fi
  fi
  [ "$broken" = "1" ] && return 1
  return 0
}

# ==========================================================================
# --verify
# ==========================================================================
action_verify() {
  [ -f "$ARTIFACTS/manifest.json" ] || die "artifacts 未构建：先 --build（$ARTIFACTS）"
  [ -f "$VERIFY_PY" ] || die "缺少 tools/selfhost_switch_verify.py"
  if [ "$DRY_RUN" = "1" ]; then
    say "selfhost_switch --verify --dry-run（不写盘）"
    say "  artifacts : $ARTIFACTS"
    say "  [1] canonical -O0：seed canonical asm/IR vs stage0 -O0 契约 env（$( [ "$QUICK" = "1" ] && echo "约 48 例" || echo "全量 572 例")）"
    say "  [1b] M4 信息项：seed -O2 vs stage0 -O2 asm 逐字节率（不参与 PASS/FAIL）"
    say "  [2] e2e/io：安装布局 wrapper build+run vs CPython3（$( [ "$QUICK" = "1" ] && echo "12 例" || echo "51 例")）"
    if [ "$SKIP_TESTS_RUN" = "1" ]; then
      say "  [3] tests/run 抽样：SKIP（--no-tests-run）"
    else
      say "  [3] tests/run 抽样：wrapper build+run vs 纯 stage0（-O0 26 例 / -O2 13 例）"
    fi
    say "  json      : $VERIFY_JSON"
    return 0
  fi
  need_tools
  local extra=""
  [ "$QUICK" = "1" ] && extra="$extra --quick"
  [ "$SKIP_TESTS_RUN" = "1" ] && extra="$extra --no-tests-run"
  [ -n "$TESTS_RUN_TARGET" ] && extra="$extra --tests-run-target $TESTS_RUN_TARGET"
  python3 "$VERIFY_PY" --artifacts "$ARTIFACTS" --json "$VERIFY_JSON" --jobs "$JOBS" $extra
  return $?
}

case "$ACTION" in
  build) action_build ;;
  install) action_install ;;
  enable) action_enable ;;
  disable) action_disable ;;
  status) action_status ;;
  verify) action_verify ;;
  *) die "unknown action: $ACTION" ;;
esac
exit $?
