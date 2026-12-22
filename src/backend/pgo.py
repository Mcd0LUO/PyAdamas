# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：asm_pgo.py —— P31 离线 PGO 档案/训练探针/布局分支概率。
# 顺序契约：asm_o2_layout.py → asm_pgo.py → asm_emit_alu.py。
# 仅入口单文件、x86_64 SysV、O2/O3、显式 PYADAMAS_PGO_* 开启；训练探针只在
# 训练编译期发出，最终代码无探针；计数只作为布局分支概率提示，不改 CFG/隐式
# fall-through/EH 硬约束。
# ── R43-SPLIT-HEADER 结束 ──

import os
import sys

PGO_VERSION: int = 1
PGO_MAX_BYTES: int = 4 * 1024 * 1024
PGO_MAX_COUNT: int = 1 << 60


def pgo_warn(plan: OutputPlan, reason: str) -> None:
    plan.pgo_valid = 0
    plan.pgo_reason = reason
    if plan.pgo_warned == 0:
        plan.pgo_warned = 1
        sys.stderr.write("pyadamas: PGO ignored: " + reason + "\n")


def pgo_parse_uint(s: str) -> int:
    if len(s) == 0:
        return -1
    v: int = 0
    i: int = 0
    while i < len(s):
        o: int = ord(s[i])
        if o < 48 or o > 57:
            return -1
        digit: int = o - 48
        if v > PGO_MAX_COUNT // 10:
            return -1
        v = v * 10
        if v > PGO_MAX_COUNT - digit:
            return -1
        v = v + digit
        i += 1
    return v


def pgo_cfg_hash(m: Module) -> str:
    h: int = 2166136261
    i: int = 0
    while i < len(m.funcs):
        f: Func = m.funcs[i]
        s: str = "f" + str(f.idx) + ":" + f.irname + ":" + str(len(f.blocks)) + ";"
        k: int = 0
        while k < len(s):
            h = ((h ^ ord(s[k])) * 16777619) & 0xFFFFFFFF
            k += 1
        bi: int = 0
        while bi < len(f.blocks):
            blk: Block = f.blocks[bi]
            s = "b" + str(len(blk.insts)) + ";"
            if len(blk.insts) > 0:
                last: Inst = blk.insts[len(blk.insts) - 1]
                s = s + last.op + "|" + str(last.tgt) + "|" + str(last.tgt2) + ";"
            k = 0
            while k < len(s):
                h = ((h ^ ord(s[k])) * 16777619) & 0xFFFFFFFF
                k += 1
            bi += 1
        i += 1
    return str(h)


def pgo_capture_cfg(m: Module) -> None:
    plan: OutputPlan = m.plan
    if plan.pgo_cfg_captured == 0:
        plan.pgo_cfg_pre = pgo_cfg_hash(m)
        plan.pgo_cfg_captured = 1


def pgo_func_eligible(m: Module, f: Func) -> int:
    if m.plan.opt2 != 1:
        return 0
    if m.plan.target != "x86_64-sysv":
        return 0
    if m.plan.identity.entry != 1:
        return 0
    if f.idx < 0:
        return 0
    if f.is_gen != 0 or f.is_gen_wrapper != 0:
        return 0
    if f.idx < len(m.handler_flags) and m.handler_flags[f.idx] != 0:
        return 0
    if len(f.blocks) < 3:
        return 0
    return 1


def pgo_block_id(m: Module, f: Func, bi: int) -> int:
    n: int = 0
    i: int = 0
    while i < len(m.funcs):
        g: Func = m.funcs[i]
        if pgo_func_eligible(m, g):
            if g is f:
                return n + bi
            n += len(g.blocks)
        i += 1
    return -1


def pgo_emit_block_probe(st: EmitState, m: Module, f: Func, bi: int) -> None:
    if m.plan.pgo_train != 1:
        return
    if pgo_func_eligible(m, f) == 0:
        return
    ident: int = pgo_block_id(m, f, bi)
    if ident < 0:
        return
    emit(st, "\tpushfq")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset 8")
    emit(st, "\tlock incq pa_pgo_counts+" + str(8 * ident) + "(%rip)")
    emit(st, "\tpopfq")
    if st.abi.gnu_cfi == 1:
        emit(st, "\t.cfi_adjust_cfa_offset -8")


def pgo_write_schema(m: Module) -> None:
    plan: OutputPlan = m.plan
    if plan.pgo_train != 1 or plan.pgo_schema == "":
        return
    pgo_capture_cfg(m)
    total: int = 0
    i: int = 0
    while i < len(m.funcs):
        f: Func = m.funcs[i]
        if pgo_func_eligible(m, f) == 1:
            total += len(f.blocks)
        i += 1
    lines: list[str] = []
    lines.append("PYADAMAS-PGO-SCHEMA 1")
    lines.append("source " + plan.pgo_source)
    lines.append("opt " + plan.pgo_opt)
    lines.append("target " + plan.target)
    lines.append("cfg " + plan.pgo_cfg_pre)
    lines.append("blocks " + str(total))
    i = 0
    while i < len(m.funcs):
        f = m.funcs[i]
        if pgo_func_eligible(m, f) == 1:
            bi: int = 0
            while bi < len(f.blocks):
                lines.append("block " + str(f.idx) + " " + str(bi) + " " + str(pgo_block_id(m, f, bi)))
                bi += 1
        i += 1
    fo = open(plan.pgo_schema, "w")
    fo.write("\n".join(lines) + "\n")
    fo.close()


def pgo_load_profile(plan: OutputPlan, path: str, target: str) -> None:
    if not os.path.isfile(path):
        pgo_warn(plan, "profile missing: " + path)
        return
    if not os.access(path, os.R_OK):
        pgo_warn(plan, "profile unreadable: " + path)
        return
    if os.path.getsize(path) > PGO_MAX_BYTES:
        pgo_warn(plan, "profile too large: " + path)
        return
    fo = open(path, "r")
    text: str = fo.read()
    fo.close()
    lines: list[str] = text.splitlines()
    if len(lines) == 0:
        pgo_warn(plan, "empty profile: " + path)
        return
    if lines[0] != "PYADAMAS-PGO 1":
        pgo_warn(plan, "bad profile header: " + path)
        return
    src: str = ""
    opt: str = ""
    tgt: str = ""
    cfg: str = ""
    want: int = -1
    seen: int = 0
    blocks: dict[str, int] = {}
    fields_seen: dict[str, int] = {}
    i: int = 1
    while i < len(lines):
        ln: str = lines[i]
        if ln == "":
            pgo_warn(plan, "blank profile line: " + path)
            return
        parts: list[str] = ln.split()
        if len(parts) == 0:
            pgo_warn(plan, "blank profile line: " + path)
            return
        if parts[0] == "block":
            if want < 0 or len(parts) != 4:
                pgo_warn(plan, "truncated profile block: " + path)
                return
            fidx: int = pgo_parse_uint(parts[1])
            bi: int = pgo_parse_uint(parts[2])
            cnt: int = pgo_parse_uint(parts[3])
            if fidx < 0 or bi < 0 or cnt < 0:
                pgo_warn(plan, "bad profile block count: " + path)
                return
            key: str = str(fidx) + ":" + str(bi)
            if key in blocks:
                pgo_warn(plan, "duplicate profile block: " + path)
                return
            blocks[key] = cnt
            seen += 1
        elif len(parts) == 2:
            if parts[0] in fields_seen:
                pgo_warn(plan, "duplicate profile field: " + path)
                return
            fields_seen[parts[0]] = 1
            if parts[0] == "source":
                src = parts[1]
            elif parts[0] == "opt":
                opt = parts[1]
            elif parts[0] == "target":
                tgt = parts[1]
            elif parts[0] == "cfg":
                cfg = parts[1]
            elif parts[0] == "blocks":
                want = pgo_parse_uint(parts[1])
                if want < 0:
                    pgo_warn(plan, "bad profile block total: " + path)
                    return
            else:
                pgo_warn(plan, "unknown profile field: " + path)
                return
        else:
            pgo_warn(plan, "malformed profile line: " + path)
            return
        i += 1
    if want < 0 or seen != want or src == "" or opt == "" or tgt == "" or cfg == "":
        pgo_warn(plan, "truncated or incomplete profile: " + path)
        return
    if opt != "2" and opt != "3":
        pgo_warn(plan, "bad profile opt level: " + path)
        return
    if tgt != target:
        pgo_warn(plan, "profile target mismatch: " + path)
        return
    if plan.pgo_opt != "" and opt != plan.pgo_opt:
        pgo_warn(plan, "profile opt mismatch: " + path)
        return
    if plan.pgo_source != "" and src != plan.pgo_source:
        pgo_warn(plan, "profile source mismatch: " + path)
        return
    plan.pgo_source = src
    plan.pgo_opt = opt
    plan.pgo_target = tgt
    plan.pgo_cfg = cfg
    plan.pgo_blocks = blocks
    plan.pgo_valid = 1


def pgo_configure(plan: OutputPlan, target: str) -> None:
    train: str = os.getenv("PYADAMAS_PGO_TRAIN") or ""
    schema: str = os.getenv("PYADAMAS_PGO_SCHEMA") or ""
    profile: str = os.getenv("PYADAMAS_PGO_PROFILE") or ""
    plan.pgo_confirm = os.getenv("PYADAMAS_PGO_CONFIRM") or ""
    if train == "" and profile == "":
        return
    plan.pgo_source = os.getenv("PYADAMAS_PGO_SOURCE") or ""
    plan.pgo_opt = os.getenv("PYADAMAS_PGO_OPT") or ""
    if profile != "":
        plan.pgo_requested = 1
    if os.getenv("PYADAMAS_LTO") == "1":
        pgo_warn(plan, "LTO+PGO combination is unsupported")
        return
    if plan.opt2 != 1:
        pgo_warn(plan, "PGO requires O2/O3")
        return
    if target != "x86_64-sysv":
        pgo_warn(plan, "PGO target unsupported: " + target)
        return
    if plan.identity.entry != 1:
        pgo_warn(plan, "PGO only supports the entry module")
        return
    if train == "1" and profile != "":
        pgo_warn(plan, "training and profile consumption cannot be combined")
        return
    if train == "1":
        if schema == "":
            pgo_warn(plan, "PYADAMAS_PGO_SCHEMA required for training")
            return
        plan.pgo_train = 1
        plan.pgo_schema = schema
        return
    if profile != "":
        pgo_load_profile(plan, profile, target)


def pgo_validate_profile(m: Module) -> int:
    plan: OutputPlan = m.plan
    if plan.pgo_valid != 1:
        return 0
    if plan.pgo_cfg_checked == 1:
        return 1
    plan.pgo_cfg_checked = 1
    pgo_capture_cfg(m)
    if plan.pgo_cfg_pre != plan.pgo_cfg:
        pgo_warn(plan, "profile CFG mismatch")
        return 0
    total: int = 0
    i: int = 0
    while i < len(m.funcs):
        f: Func = m.funcs[i]
        if pgo_func_eligible(m, f) == 1:
            bi: int = 0
            while bi < len(f.blocks):
                key: str = str(f.idx) + ":" + str(bi)
                if key not in plan.pgo_blocks:
                    pgo_warn(plan, "profile block set mismatch")
                    return 0
                total += 1
                bi += 1
        i += 1
    if total != len(plan.pgo_blocks):
        pgo_warn(plan, "profile extra blocks")
        return 0
    return 1


def pgo_apply_branch_probs(m: Module, f: Func, g: LayCfg, pt: list[float], pt2: list[float]) -> int:
    plan: OutputPlan = m.plan
    if plan.pgo_valid != 1:
        g.pgo_used = 0
        return 0
    if pgo_validate_profile(m) == 0:
        g.pgo_used = 0
        return 0
    used: int = 0
    u: int = 0
    while u < g.n:
        blk: Block = f.blocks[u]
        if len(blk.insts) > 0:
            last: Inst = blk.insts[len(blk.insts) - 1]
            if last.op == "branch":
                t: int = last.tgt
                t2: int = last.tgt2
                ct: int = plan.pgo_blocks.get(str(f.idx) + ":" + str(t), -1)
                c2: int = plan.pgo_blocks.get(str(f.idx) + ":" + str(t2), -1)
                if ct >= 0 and c2 >= 0 and ct + c2 > 0:
                    pt[u] = float(ct) / float(ct + c2)
                    pt2[u] = 1.0 - pt[u]
                    used += 1
        u += 1
    g.pgo_used = used
    return used


def pgo_write_confirm(m: Module) -> None:
    plan: OutputPlan = m.plan
    if plan.pgo_confirm == "":
        return
    pgo_capture_cfg(m)
    status: str = "none"
    if plan.pgo_requested == 1:
        if plan.pgo_valid == 1:
            if plan.pgo_used_branches > 0:
                status = "used"
            else:
                status = "no_hit"
        else:
            status = "ignored"
    lines: list[str] = ["PYADAMAS-PGO-CONFIRM 1", "status " + status]
    if status == "used" or status == "no_hit":
        lines.append("cfg " + plan.pgo_cfg_pre)
        lines.append("profile_cfg " + plan.pgo_cfg)
        lines.append("used_branches " + str(plan.pgo_used_branches))
        total: int = 0
        i: int = 0
        while i < len(m.funcs):
            f: Func = m.funcs[i]
            if pgo_func_eligible(m, f) == 1:
                total += len(f.blocks)
            i += 1
        lines.append("blocks " + str(total))
        i = 0
        while i < len(m.funcs):
            f = m.funcs[i]
            if pgo_func_eligible(m, f) == 1:
                bi: int = 0
                while bi < len(f.blocks):
                    lines.append("block " + str(f.idx) + " " + str(bi))
                    bi += 1
            i += 1
    else:
        if plan.pgo_reason != "":
            lines.append("reason " + plan.pgo_reason)
        lines.append("cfg " + plan.pgo_cfg_pre)
        if plan.pgo_cfg != "":
            lines.append("profile_cfg " + plan.pgo_cfg)
        lines.append("used_branches 0")
        lines.append("blocks 0")
    fo = open(plan.pgo_confirm, "w")
    fo.write("\n".join(lines) + "\n")
    fo.close()
    if plan.pgo_requested == 1:
        if plan.pgo_valid == 1:
            if plan.pgo_used_branches > 0:
                sys.stderr.write("pyadamas: PGO used: branches=" + str(plan.pgo_used_branches) + "\n")
            else:
                sys.stderr.write("pyadamas: PGO no branch matched\n")
