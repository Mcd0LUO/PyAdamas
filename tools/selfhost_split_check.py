#!/usr/bin/env python3
"""tools/selfhost_split_check.py —— R39 自举源码拆分等价性校验（拆分段拼回原文件逐字节）。

背景：R39 把过大的 selfhost/asm.py、selfhost/lower.py 按原文件行序拆成多段
（纯文本切片 + 每段文件头的 R39-SPLIT-HEADER 契约注释，无逻辑改动）。所有 harness
用显式文件列表按序 cat 拼接（禁止 glob 排序）。

本工具不调用 stage0、不构建，只做三项静态校验：
  1) 顺序契约：每个拆分段头部必须有 R39-SPLIT-HEADER 块且含「顺序契约：」行；
  2) 逆变换：剥离各段头块后按显式顺序拼接，必须与基线提交里的原文件逐字节相同
     （sha256 相等；等价于「除文件名/头注释外按行序完全一致」）；R39 之后
     唯一有意修改（i2s 快路径修复）以 KNOWN_DELTAS 记录，按「baseline+替换」比较；
  3) 顶层符号：拼回文件的顶层名字序列与基线 AST 的顶层名字序列一致（无重名/丢名）。

用法：python3 tools/selfhost_split_check.py [--baseline REV]
      --baseline REV  基线 git 提交（默认 6747e514，R39 drain 合入后的 master）
退出码：0 = 等价；1 = 不等价；2 = 环境/文件缺失。
"""
import argparse
import ast
import hashlib
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SELFHOST = os.path.join(ROOT, "selfhost")
HB = "# ── R39-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──"
HE = "# ── R39-SPLIT-HEADER 结束 ──"

# 显式顺序（与全部 harness 的 cat 列表一致）：(组名, 基线文件, 拆分段列表)
GROUPS = [
    ("asm", "asm.py", ["asm_parse.py", "asm_analysis.py", "asm_emit.py", "asm.py"]),
    ("lower", "lower.py", ["lower_base.py", "lower_expr.py", "lower_stmt.py"]),
]


# R39 i2s 修复（复刻 backend/ops_cmp.cpp gen_convert 的 str(int) <10 驻留表内联快路径）
# 对拆分段内容的唯一有意修改：等价性校验按「baseline 应用该处替换后」比较。
OLD_I2S_BLOCK = "        # R39：str(int/bool) 的朴素路径（语义正确）。stage0 -O0 还有 <10\n        # 驻留表内联快路径（PYADAMAS_I2S_RANGE），本轮未复刻 → asm 非逐字节。\n        # TODO(R40)：复刻 pa_char_tab 快路径做到 asm 逐字节。\n        if from_ty == \"bool\":\n            emit2(st, \"movq\", src_mop(f, st, ins.uses[0]), \"%rdi\")\n            emit1(st, \"call\", \"pa_str_from_bool\")\n            if d != \"%rax\":\n                emit2(st, \"movq\", \"%rax\", d)\n            return\n        if from_ty == \"int\" or from_ty == \"i32\" or from_ty == \"u64\":\n            emit2(st, \"movq\", src_mop(f, st, ins.uses[0]), \"%rdi\")\n            emit1(st, \"call\", \"pa_str_from_i64\")\n            if d != \"%rax\":\n                emit2(st, \"movq\", \"%rax\", d)\n            return\n"
NEW_I2S_BLOCK = "        # R15/R27：str(int) 的个位数内联快路径（stage0 默认开）。0 <= v < 10 的结果\n        # 恒等于 pa_char_tab['0'+v] 驻留对象（= 运行时 pa_str_from_i64 同分支返回值），\n        # 负数与 >=10 落回运行时，语义逐位不变。复刻 backend/ops_cmp.cpp gen_convert\n        # 的 -O0 形态；两次 fresh_label 的分配顺序必须与 stage0 一致（决定后续标签号）。\n        # canonical 固定开关：PYADAMAS_STR_INT_INLINE=1 / PYADAMAS_I2S_RANGE=0。\n        if from_ty == \"bool\":\n            emit2(st, \"movq\", src_mop(f, st, ins.uses[0]), \"%rdi\")\n            emit1(st, \"call\", \"pa_str_from_bool\")\n            if d != \"%rax\":\n                emit2(st, \"movq\", \"%rax\", d)\n            return\n        if from_ty == \"int\" or from_ty == \"i32\" or from_ty == \"u64\":\n            slow: int = st.lc[0]\n            st.lc[0] += 1\n            done: int = st.lc[0]\n            st.lc[0] += 1\n            emit2(st, \"movq\", src_mop(f, st, ins.uses[0]), \"%rdi\")\n            emit2(st, \"cmpq\", \"$10\", \"%rdi\")\n            emit1(st, \"jae\", \".Li2sslow_\" + str(slow))\n            emit1(st, \"leaq\", \"pa_char_tab+384(%rip), %r10\")\n            emit2(st, \"movq\", \"(%r10,%rdi,8)\", \"%rax\")\n            emit1(st, \"jmp\", \".Li2sdone_\" + str(done))\n            emit(st, \".Li2sslow_\" + str(slow) + \":\")\n            if from_ty == \"u64\":\n                emit1(st, \"call\", \"pa_str_from_u64\")\n            else:\n                emit1(st, \"call\", \"pa_str_from_i64\")\n            emit(st, \".Li2sdone_\" + str(done) + \":\")\n            if d != \"%rax\":\n                emit2(st, \"movq\", \"%rax\", d)\n            return\n"

KNOWN_DELTAS = {
    "asm": [(OLD_I2S_BLOCK, NEW_I2S_BLOCK)],
}


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def strip_header(name, text):
    """剥离文件头的 R39-SPLIT-HEADER 块；返回 (body, ok, contract_ok)。"""
    lines = text.splitlines(keepends=True)
    body = []
    inside = False
    starts = 0
    ends = 0
    contract = False
    for ln in lines:
        s = ln.rstrip("\n")
        if s == HB:
            if inside:
                return "".join(body), False, contract
            inside = True
            starts += 1
            continue
        if s == HE:
            if not inside:
                return "".join(body), False, contract
            inside = False
            ends += 1
            continue
        if inside:
            if "顺序契约：" in s:
                contract = True
            continue
        body.append(ln)
    ok = (not inside) and starts == 1 and ends == 1
    return "".join(body), ok, contract


def sha256(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def top_names(text):
    tree = ast.parse(text)
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for t in node.targets:
                if isinstance(t, ast.Name):
                    names.append(t.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.append(node.target.id)
    return names


def baseline_text(rev, name):
    p = subprocess.run(["git", "-C", ROOT, "show", rev + ":selfhost/" + name],
                       capture_output=True)
    if p.returncode != 0:
        return None, p.stderr.decode("utf-8", "replace")
    return p.stdout.decode("utf-8", "surrogateescape"), ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--baseline", default="6747e514")
    args = ap.parse_args()

    bad = 0
    for group, base_name, parts in GROUPS:
        print("== " + group + " (基线 selfhost/" + base_name + " @" + args.baseline + ") ==")
        print("%-18s %6s  %-16s %s" % ("part", "lines", "sha256[:16]", "header/契约"))
        cat = []
        total = 0
        for name in parts:
            path = os.path.join(SELFHOST, name)
            if not os.path.isfile(path):
                print("FAIL: missing " + path, file=sys.stderr)
                return 2
            text = read_text(path)
            body, hdr_ok, contract_ok = strip_header(name, text)
            nl = len(text.splitlines())
            total += nl
            print("%-18s %6d  %-16s %s" % (name, nl, sha256(body)[:16],
                                           ("OK" if hdr_ok else "BAD-HEADER") +
                                           ("/契约OK" if contract_ok else "/缺顺序契约")))
            if not hdr_ok or not contract_ok:
                bad += 1
            cat.append(body)
        rebuilt = "".join(cat)
        base, err = baseline_text(args.baseline, base_name)
        if base is None:
            print("FAIL: cannot read baseline " + base_name + ": " + err, file=sys.stderr)
            return 2
        expected = base
        delta_n = 0
        for old, new in KNOWN_DELTAS.get(group, []):
            if old in expected:
                expected = expected.replace(old, new, 1)
                delta_n += 1
        same = rebuilt == expected
        tag = ("EQUAL(+%d recorded delta)" % delta_n) if delta_n else "EQUAL(逐字节)"
        print("  parts=%d lines=%d | rebuilt sha256=%s | baseline sha256=%s | %s" %
              (len(parts), total, sha256(rebuilt)[:16], sha256(base)[:16],
               tag if same else "MISMATCH"))
        if not same:
            bad += 1
            a = rebuilt.splitlines()
            b = base.splitlines()
            for i in range(min(len(a), len(b))):
                if a[i] != b[i]:
                    print("  first diff line %d: rebuilt=%r baseline=%r" % (i + 1, a[i], b[i]))
                    break
            if len(a) != len(b):
                print("  line count rebuilt=%d baseline=%d" % (len(a), len(b)))
        try:
            na = top_names(rebuilt)
            nb = top_names(base)
        except SyntaxError as e:
            print("  FAIL: AST parse error: " + str(e))
            bad += 1
            na = []
            nb = []
        if na != nb:
            bad += 1
            print("  FAIL: 顶层名字序列不一致 rebuilt=%d baseline=%d" % (len(na), len(nb)))
        else:
            print("  顶层名字: %d 个，序列与基线一致（无重名/丢名）" % len(na))
        print("")
    if bad:
        print("selfhost_split_check: FAIL (%d)" % bad, file=sys.stderr)
        return 1
    print("selfhost_split_check: OK（拆分段逆变换 == 基线原文件逐字节，顺序契约齐全）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
