#!/usr/bin/env python3
"""check_str_ops.py —— StrOp「位置 ABI」闸门（P0-5）。

背景：src/ir/ops.h 的 `enum class StrOp` 用「枚举序号」当操作码，lower 把
static_cast<int64_t>(op) 直接传给 runtime/rt_str.c 的 pa_str_method，C 侧再用
`case N:` 分派。两侧顺序/编号一旦错位，不会崩、不会报错，只会静默调错方法
（结果静默错值），所以必须做成闸门。

检查项：
  1. ops.h 里 StrOp 的每个枚举值 v，在 pa_str_method 顶层 switch 里有且仅有
     一个 `case v:`；反之每个顶层 case 编号都必须对应一个 StrOp 枚举项。
     当前基线是 42 项 ↔ 41 个 case，差额 33=Decode 是显式 allowlist（见下）。
  2. case 标签同一行的 `/* 方法名 */` 注释必须与枚举名对得上——这条防的是
     「枚举重排 + case 重排」这种数字集合不变、语义却错位的漂移。
  3. 嵌套 switch 的 case 标签（pa_str_method 里 case 28=isalnum 内部的二级
     switch，标签 23–27）按花括号深度识别，必须在 KNOWN_NESTED 显式登记，
     且必须落在 case 28 与 case 29 之间；新增/变化一律失败（不能静默放过）。
  4. 已知例外消失时（例如将来补上 case 33），脚本会要求删除 allowlist 条目，
     防止 allowlist 腐化成静默放过。

用法：
  python3 tools/check_str_ops.py            # 检查当前树：一致=0，不一致=1
  python3 tools/check_str_ops.py --selftest # 自测：临时副本注入错位必须非 0
  bash tests/check_size.sh                  # 闸门里已接入（默认树必须绿）
"""
import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPS_REL = "src/ir/ops.h"
RT_REL = "runtime/rt_str.c"

# ── 显式 allowlist：StrOp 有、pa_str_method 没有的枚举值 ───────────────────
# 键 = StrOp 枚举值；值 = (枚举名, 证据/修法)。
# 当前唯一例外（审计于 0.9xx，基准 6e57a593）：
#   33 = Decode。证据：
#     a) str.decode() 不是 CPython 的 str 方法（只有 bytes.decode()），
#        bytes.decode 走 RtFn::BytesDecode，见 src/lower/method/method_str.cpp:263；
#     b) 全仓 grep 不到任何 `StrOp::Decode` 使用点（只有 ops.h 的枚举定义）；
#     c) pa_str_method 自始没有 case 33。
#   => 这是一个未接线的死枚举项，不是「实现丢了」。修法（另一个决策，本闸门
#      不顺手改）：若确认不需要，从 ops.h 删除 Decode 并把后面枚举整体前移
#      （同步改 C 侧 case 34..41），或补一个 case 33。改完删掉本条目。
KNOWN_MISSING = {
    33: ("Decode", "无实现/无使用点：str.decode 不是 CPython str 方法，bytes.decode 走 RtFn::BytesDecode"),
}

# ── 显式登记的「嵌套 switch case 标签」──────────────────────────────────────
# pa_str_method 的 case 28（isalnum）块内部对同一个 op 又做了一次 switch（按
# 字符的快路径），其标签 23–27 与顶层同名、但属于另一个 switch 语句，不是
# StrOp 的分派点。解析器用花括号深度把它们识别为「嵌套标签」；这里显式登记
# 值集合与合法位置（必须在顶层 case 28 与 case 29 之间）。出现新的嵌套标签、
# 或这些标签跑到外层/别处，脚本直接失败——不允许「看起来像覆盖了」而静默放过。
KNOWN_NESTED = {
    23: "isdigit 快路径",
    24: "isalpha 快路径",
    25: "isspace 快路径",
    26: "isupper 快路径",
    27: "islower 快路径",
}

# ── 方法名对账表：StrOp 枚举名 -> case 标签同行注释必须以该前缀开头 ─────────
# 这是「名字 ↔ 编号」的第二条独立证据：只对数字集合时，把枚举里两项互换、
# 同时把 C 侧 case 数字互换，集合仍然相等、检查会假绿；注释对账能抓住它。
# 新增 StrOp 时必须在此登记（否则失败），避免新项静默绕过注释校验。
COMMENT_PREFIX = {
    "Upper": "upper",
    "Lower": "lower",
    "Strip": "strip",
    "LStrip": "lstrip",
    "RStrip": "rstrip",
    "StripChars": "strip(chars)",
    "LStripChars": "lstrip(chars)",
    "RStripChars": "rstrip(chars)",
    "SplitWs": "split()",
    "SplitSep": "split(sep",
    "Join": "join(parts)",
    "JoinOwn": "R26：join(parts)",  # R26：join(parts) 后 dec(parts) 的所有权融合
    "SbFinish": "R30：builder 收尾",  # R30：parts 是 str builder（直接写字节缓冲）
    "SbFinishP": "R35：builder 字节+码点差",  # R35：SbFinishP 用字节+码点差还原 pub
    "Replace": "replace(old",
    "Find": "find(sub",
    "RFind": "rfind",
    "StartsWith": "startswith",
    "EndsWith": "endswith",
    "StartsWithTuple": "startswith(tuple",
    "EndsWithTuple": "endswith(tuple",
    "Count": "count(sub)",
    "ZFill": "zfill(width)",
    "LJust": "ljust(width",
    "RJust": "rjust",
    "Center": "center",
    "Capitalize": "capitalize",
    "Title": "title",
    "IsDigit": "isdigit",
    "IsAlpha": "isalpha",
    "IsSpace": "isspace",
    "IsUpper": "isupper",
    "IsLower": "islower",
    "IsAlphaNum": "isalnum",
    "RemovePrefix": "removeprefix",
    "RemoveSuffix": "removesuffix",
    "SplitLines": "splitlines",
    "Encode": "encode",
    "Decode": "decode",
    "IsAscii": "isascii",
    "RIndex": "rindex",
    "SwapCase": "swapcase",
    "ExpandTabs": "expandtabs",
    "Translate": "translate",
    "RSplit": "rsplit(sep",
    "SplitWsMax": "split(None",
    "RSplitWsMax": "rsplit(None",
}


def mask_c(text):
    """把 C 源码的注释/字符串/字符字面量替换成空格（保留换行与原长度）。

    这样后续按行号/偏移定位仍然有效，同时不会把注释里的 case/花括号/逗号
    当成代码。"""
    out = list(text)
    i, n = 0, len(text)
    state = "code"
    while i < n:
        c = text[i]
        if state == "code":
            if c == "/" and i + 1 < n and text[i + 1] == "/":
                out[i] = out[i + 1] = " "
                i += 2
                state = "line"
            elif c == "/" and i + 1 < n and text[i + 1] == "*":
                out[i] = out[i + 1] = " "
                i += 2
                state = "block"
            elif c == "\"":
                out[i] = " "
                i += 1
                state = "string"
            elif c == "\'":
                out[i] = " "
                i += 1
                state = "char"
            else:
                i += 1
        elif state == "line":
            if c == "\n":
                state = "code"
            else:
                out[i] = " "
            i += 1
        elif state == "block":
            if c == "*" and i + 1 < n and text[i + 1] == "/":
                out[i] = out[i + 1] = " "
                i += 2
                state = "code"
            else:
                if c != "\n":
                    out[i] = " "
                i += 1
        else:  # string / char
            quote = "\"" if state == "string" else "\'"
            if c == "\\" and i + 1 < n:
                if text[i] != "\n":
                    out[i] = " "
                if text[i + 1] != "\n":
                    out[i + 1] = " "
                i += 2
            elif c == quote:
                out[i] = " "
                i += 1
                state = "code"
            else:
                if c != "\n":
                    out[i] = " "
                i += 1
    return "".join(out)


def brace_match(masked, open_idx, what):
    depth = 0
    for i in range(open_idx, len(masked)):
        if masked[i] == "{":
            depth += 1
        elif masked[i] == "}":
            depth -= 1
            if depth == 0:
                return i
    raise ValueError("花括号不配平：" + what)


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def parse_enum(masked):
    """解析 enum class StrOp，返回 [(名字, 值)]（保持声明顺序）。"""
    m = re.search(r"enum\s+class\s+StrOp\s*:\s*int64_t\s*\{", masked)
    if not m:
        raise ValueError(OPS_REL + " 里找不到 `enum class StrOp : int64_t {`")
    body_open = m.end() - 1
    body_end = brace_match(masked, body_open, "StrOp 枚举")
    entries = []
    prev = -1
    for item in masked[body_open + 1:body_end].split(","):
        s = item.strip()
        if not s:
            continue
        mm = re.fullmatch(r"([A-Za-z_]\w*)\s*(?:=\s*(-?\d+))?", s, re.S)
        if not mm:
            raise ValueError("无法解析的 StrOp 枚举项：" + repr(s))
        value = int(mm.group(2)) if mm.group(2) is not None else prev + 1
        if value <= prev:
            raise ValueError("StrOp::%s 的值 %d 没有按枚举顺序递增（上一项 %d）"
                             % (mm.group(1), value, prev))
        entries.append((mm.group(1), value))
        prev = value
    if not entries:
        raise ValueError("StrOp 枚举是空的")
    return entries


def parse_cases(masked, orig):
    """定位 pa_str_method 顶层 `switch (op)`，返回所有 case 标签的
    [(值, 相对 switch 体的花括号深度, 原文字节偏移)]。"""
    m = re.search(r"\bint64_t\s+pa_str_method\s*\(", masked)
    if not m:
        raise ValueError(RT_REL + " 里找不到 `int64_t pa_str_method(` 定义")
    fn_open = masked.index("{", m.end())
    fn_end = brace_match(masked, fn_open, "pa_str_method")
    sm = re.search(r"\bswitch\s*\(\s*op\s*\)\s*\{", masked[fn_open:fn_end + 1])
    if not sm:
        raise ValueError("pa_str_method 里找不到 `switch (op) {`")
    sw_open = fn_open + sm.start() + sm.group(0).rindex("{")
    sw_end = brace_match(masked, sw_open, "pa_str_method 的 switch (op)")
    base = sw_open + 1
    labels = []
    for cm in re.finditer(r"\bcase\s+([0-9]+)\s*:", masked[base:sw_end]):
        pos = base + cm.start()
        rel = masked[base:pos]
        depth = rel.count("{") - rel.count("}")
        labels.append((int(cm.group(1)), depth, pos))
    return labels


def same_line_comment(text, pos):
    """取 pos 所在行里的 /* ... */ 注释内容（原文，未 mask）。"""
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    if end < 0:
        end = len(text)
    m = re.search(r"/\*\s*(.*?)\s*\*/", text[start:end])
    return m.group(1) if m else None


def check(root):
    """返回错误消息列表；空列表表示一致。"""
    try:
        ops_text = (root / OPS_REL).read_text(encoding="utf-8", errors="replace")
        rt_text = (root / RT_REL).read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return ["读文件失败：" + str(e)]
    masked_ops = mask_c(ops_text)
    masked_rt = mask_c(rt_text)
    try:
        entries = parse_enum(masked_ops)
        labels = parse_cases(masked_rt, rt_text)
    except ValueError as e:
        return ["解析失败：" + str(e)]

    errors = []
    enum_by_val = {v: name for name, v in entries}
    top = {}      # 值 -> (行号, 原文偏移)
    nested = []   # (值, 原文偏移)
    for value, depth, pos in labels:
        if depth == 0:
            if value in top:
                errors.append("pa_str_method 顶层 switch 里 case %d 重复"
                              "（第 %d 行与第 %d 行）"
                              % (value, top[value][0], line_of(rt_text, pos)))
            else:
                top[value] = (line_of(rt_text, pos), pos)
        elif depth > 0:
            nested.append((value, pos))

    # ① 枚举 -> case：缺 case 必须是显式 allowlist，且 allowlist 名字要对得上。
    for name, value in entries:
        if value in top:
            continue
        if value not in KNOWN_MISSING:
            errors.append("StrOp::%s（值 %d）在 pa_str_method 里没有对应的"
                          " `case %d:`（新增不一致；确属有意请登记 KNOWN_MISSING"
                          " 并写明证据）" % (name, value, value))
            continue
        allowed_name, reason = KNOWN_MISSING[value]
        if allowed_name != name:
            errors.append("KNOWN_MISSING[%d] 登记的是 %s，但 ops.h 里该值现在是"
                          " %s（枚举已漂移，allowlist 需重新评估：%s）"
                          % (value, allowed_name, name, reason))

    # ② case -> 枚举：多出来的 case 编号没有 StrOp 对应项。
    for value in sorted(top):
        if value not in enum_by_val:
            errors.append("pa_str_method 的 case %d（第 %d 行）没有对应 StrOp"
                          " 枚举项（多出的分支）" % (value, top[value][0]))

    # ③ allowlist 自清理：例外消失时必须提示删除，否则 allowlist 会腐化。
    for value in sorted(KNOWN_MISSING):
        if value in top:
            errors.append("case %d 已经存在（KNOWN_MISSING 里 %s 的例外已消失），"
                          "请删除该 allowlist 条目" % (value, KNOWN_MISSING[value][0]))

    # ④ 名字对账：case 行注释必须与枚举名一致（抓「数字集合不变」的重排）。
    for value in sorted(top):
        if value not in enum_by_val:
            continue
        name = enum_by_val[value]
        expected = COMMENT_PREFIX.get(name)
        if expected is None:
            errors.append("StrOp::%s（值 %d）未在 COMMENT_PREFIX 登记方法名，"
                          "新增 StrOp 必须补登记（不能静默放过）" % (name, value))
            continue
        comment = same_line_comment(rt_text, top[value][1])
        if comment is None:
            errors.append("case %d（StrOp::%s，第 %d 行）同行缺 `/* 方法名 */`"
                          " 注释，无法校验位置 ABI"
                          % (value, name, top[value][0]))
        elif not comment.startswith(expected):
            errors.append("case %d（第 %d 行）注释 %r 与 StrOp::%s 期望的 %r 不一致"
                          "（枚举/case 编号可能错位）"
                          % (value, top[value][0], comment, name, expected))

    # ⑤ 嵌套 case 标签：登记集合与位置都要对得上（防止「看起来覆盖了」）。
    nested_vals = sorted(value for value, _pos in nested)
    if nested_vals != sorted(KNOWN_NESTED):
        errors.append("pa_str_method 里嵌套 switch 的 case 标签集合变了："
                      "实际 %s，已登记 %s（新增/变化必须在 KNOWN_NESTED 显式登记"
                      "并写明位置）" % (nested_vals, sorted(KNOWN_NESTED)))
    elif 28 in top and 29 in top:
        lo, hi = top[28][1], top[29][1]
        for value, pos in nested:
            if not (lo < pos < hi):
                errors.append("嵌套 case %d 不在顶层 case 28（isalnum）与 case 29"
                              " 之间，pa_str_method 结构已变化" % value)

    return errors


# ── --selftest：在临时副本里注入错位，断言脚本退出码非 0 ───────────────────

def _mutate_case_number(ops_text, rt_text):
    """把 pa_str_method 里的 `case 14:` 改成 `case 15:`：顶层重复 15 + 缺 14。"""
    idx = rt_text.index("pa_str_method(")
    head, tail = rt_text[:idx], rt_text[idx:]
    if "case 14:" not in tail:
        raise AssertionError("注入失效：rt_str.c 里找不到 case 14:")
    return ops_text, head + tail.replace("case 14:", "case 15:", 1)


def _mutate_enum_swap(ops_text, rt_text):
    """交换 StrOp 里 IsDigit/IsAlpha：数字集合不变，但名字/语义错位。"""
    if "IsDigit, IsAlpha," not in ops_text:
        raise AssertionError("注入失效：ops.h 里找不到 `IsDigit, IsAlpha,`")
    return ops_text.replace("IsDigit, IsAlpha,", "IsAlpha, IsDigit,", 1), rt_text


def _mutate_add_case33(ops_text, rt_text):
    """给 pa_str_method 补一个 case 33：Decode 例外消失，allowlist 应要求清理。"""
    idx = rt_text.index("pa_str_method(")
    brace = rt_text.index("switch (op) {", idx) + len("switch (op) {")
    return ops_text, rt_text[:brace] + "\n        case 33: return 0;" + rt_text[brace:]


def selftest():
    repo = Path(__file__).resolve().parent.parent
    ops_src = repo / OPS_REL
    rt_src = repo / RT_REL
    cases = [
        # mutate=None 表示不注入，只做「当前树副本应为绿」的正向对照。
        ("基线副本（不注入）应绿", None, 0),
        ("case 14 -> case 15（顶层重复 + 缺 14）应红", _mutate_case_number, 1),
        ("枚举 IsDigit/IsAlpha 互换（数字集合不变）应红", _mutate_enum_swap, 1),
        ("补上 case 33（Decode 例外消失）应红", _mutate_add_case33, 1),
    ]
    tmp = Path(tempfile.mkdtemp(prefix="pya-check-str-ops-"))
    failed = 0
    try:
        for i, (desc, mutate, want) in enumerate(cases):
            tree = tmp / str(i)
            (tree / "src/ir").mkdir(parents=True)
            (tree / "runtime").mkdir()
            ops_text = ops_src.read_text(encoding="utf-8")
            rt_text = rt_src.read_text(encoding="utf-8")
            if mutate is None:
                new_ops, new_rt = ops_text, rt_text
            else:
                try:
                    new_ops, new_rt = mutate(ops_text, rt_text)
                except AssertionError as e:
                    print("FAIL  %s：%s" % (desc, e))
                    failed += 1
                    continue
                if (new_ops, new_rt) == (ops_text, rt_text):
                    print("FAIL  %s：注入没有改变文件" % desc)
                    failed += 1
                    continue
            (tree / OPS_REL).write_text(new_ops, encoding="utf-8")
            (tree / RT_REL).write_text(new_rt, encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--root", str(tree)],
                capture_output=True, text=True)
            ok = proc.returncode == want
            print("%s  %s（退出码 %d，期望 %d）"
                  % ("PASS" if ok else "FAIL", desc, proc.returncode, want))
            if not ok:
                failed += 1
                detail = (proc.stdout + proc.stderr).strip().splitlines()
                for line in detail[:4]:
                    print("      " + line)
        print("selftest：%d 项通过，%d 项失败" % (len(cases) - failed, failed))
        return 0 if failed == 0 else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(
        description="StrOp 位置 ABI 闸门（ops.h 枚举序号 ↔ rt_str.c case 编号）")
    ap.add_argument("--root", default=str(ROOT),
                    help="仓库根目录（默认脚本所在仓库；自测用）")
    ap.add_argument("--selftest", action="store_true",
                    help="在临时副本注入错位，验证脚本会报错")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    root = Path(args.root)
    errors = check(root)
    if errors:
        print("StrOp 位置 ABI 不一致（%s ↔ %s）：" % (OPS_REL, RT_REL),
              file=sys.stderr)
        for msg in errors:
            print("  " + msg, file=sys.stderr)
        print("修法：让 ops.h 的 StrOp 序号与 pa_str_method 的 case 编号一一对应；"
              "确属有意的例外登记到本脚本 KNOWN_MISSING 并写明证据。",
              file=sys.stderr)
        return 1
    ops_text = (root / OPS_REL).read_text(encoding="utf-8")
    rt_text = (root / RT_REL).read_text(encoding="utf-8")
    entries = parse_enum(mask_c(ops_text))
    labels = parse_cases(mask_c(rt_text), rt_text)
    top = sum(1 for _v, d, _p in labels if d == 0)
    exc = "、".join("%d=%s" % (v, KNOWN_MISSING[v][0]) for v in sorted(KNOWN_MISSING))
    print("StrOp 位置 ABI 一致（%d 个枚举项 ↔ %d 个顶层 case；显式例外 %s；"
          "嵌套标签 %d 项已登记）"
          % (len(entries), top, exc, len(KNOWN_NESTED)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
