# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：lower_subprocess.py —— R64 T-COV：subprocess 模块（run 高频关键字 +
#   CompletedProcess 属性面）的降级表与手工实参装配（stage0 lower/module/import_native.cpp
#   的 lower_subprocess_run 口径）。
# 顺序契约：lower_fixed.py → lower_subprocess.py（各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
# ── R64 T-COV：subprocess.run 高频子集 ─────────────────────────────────────
# stage0 对照：src/lower/module/import_native.cpp lower_subprocess_run（argv 归一化 +
#   9 个默认值常量 + 关键字按书写序求值 + flags/modes 位打包 + call.rt 5 实参）与
#   src/lower/expr_assign.cpp 的 CompletedProcess 属性读取（pa_subprocess_returncode/
#   _stdout/_stderr）。运行期表通过 append 挂到 lower_native/lower_natcls 的既有表对象
#   上（本段在 lower 组尾，表已定义）；分派接线在 lower_natcls 的 callee/attr 助手。
#
# 口径要点（stage0 -O0 实测逐字节）：
#   * argv：str 实参 → pa_str_wrap_list（单元素 list，进临时栈）；list/tuple/unknown
#     原样传（tuple 与 list 同布局）。其余静态类型 fail-closed。
#   * 默认值常量按 stage0 代码序先发：capture/text/check/shell=False、timeout=-1.0、
#     cwd=""、stdin/stdout/stderr 模式=0。
#   * 关键字按书写序求值（capture_output/text/timeout/check/shell/cwd/stdin/stdout/
#     stderr）；流取值：None→0、file→pa_file_fileno、其余 coerce int。
#   * flags 位 0..3 = capture_output/text/check/shell；modes 每字段先 & 0x1FFFFF 再
#     左移 0/21/42（负值高位掩码，stage0 同口径）。
#   * 结果类型 subprocess.CompletedProcess（stage0 type_name），call.rt 返回后 push_temp。

SP_CLS_TY: str = "subprocess.CompletedProcess"
SP_POPEN_TY: str = "subprocess.Popen"

# 运行期表接线：native 常量（PIPE/STDOUT/DEVNULL 与 CPython 同值）+ 原生类属性 getter。
MOD_CONSTS += [
    "subprocess|PIPE|int|i-1",
    "subprocess|STDOUT|int|i-2",
    "subprocess|DEVNULL|int|i-3",
]

NAT_IR_TYS += [SP_CLS_TY, SP_POPEN_TY]

NAT_CLS += [
    "subprocess|CompletedProcess|" + SP_CLS_TY,
    "subprocess|Popen|" + SP_POPEN_TY,
]

NAT_ATTR += [
    "subprocess|CompletedProcess|returncode|pa_subprocess_returncode|int|0|",
    "subprocess|CompletedProcess|stdout|pa_subprocess_stdout|str|1|",
    "subprocess|CompletedProcess|stderr|pa_subprocess_stderr|str|1|",
    "subprocess|Popen|pid|pa_popen_pid|int|0|",
    "subprocess|Popen|returncode|pa_popen_returncode|int|0|",
    "subprocess|Popen|stdout|pa_popen_stdout|file|1|",
    "subprocess|Popen|stderr|pa_popen_stderr|file|1|",
    "subprocess|Popen|stdin|pa_popen_stdin|file|1|",
]


def natcls_ret_text(t: str) -> str:
    # 表内返回类型别名（'|' 是行分隔符，Optional 文本用占位符表示）。
    if t == "opt_match":
        return "re.Match | None"
    return t


def sp_is_member(mod: str, member: str) -> int:
    # subprocess 模块成员里本段接管降级的（run 与最小 Popen 面）。
    if mod == "subprocess" and (member == "run" or member == "Popen"):
        return 1
    return 0


def sp_call_ret(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    if sp_member(fn0) == "Popen":
        return SP_POPEN_TY
    return SP_CLS_TY


def sp_stream_mode(m: IrMod, f: IrFn, env: Env, e: Node) -> int:
    # stage0 subprocess_stream：None→0（继承）；file→fileno；unknown 显式拒绝；
    # 其余按 int coerce（PIPE=-1/STDOUT=-2/DEVNULL=-3 已是编译期整数常量）。
    t: str = expr_type(m, env, e)
    if t == IR_NONE:
        gen_expr(m, f, env, e)
        return e_const_int(m, f, 0)
    if t == IR_FILE:
        fv: int = gen_expr(m, f, env, e)
        return e_call_rt(m, f, "pa_file_fileno", IR_INT, [fv])
    if t == "unknown":
        unsup("subprocess.run() 的 stdin/stdout/stderr 需要是 None/PIPE/STDOUT/DEVNULL 或 file 对象（静态类型 unknown）")
        return e_const_int(m, f, 0)
    v: int = gen_expr(m, f, env, e)
    return coerce(m, f, v, t, IR_INT)


def sp_field(m: IrMod, f: IrFn, v: int, shift: int) -> int:
    # 模式字段：先掩码到 21 位再左移（负值高位是 1，stage0 同口径）。
    mask: int = e_const_int(m, f, 2097151)
    masked: int = e_bin(m, f, "and", v, mask)
    if shift == 0:
        return masked
    sh: int = e_const_int(m, f, shift)
    return e_bin(m, f, "shl", masked, sh)


def sp_run_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_subprocess_run 的 -O0 IR 逐字节复刻。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) == 0:
        unsup("subprocess.run() needs an argument list")
    aty: str = expr_type(m, env, args[0])
    argv: int = -1
    if aty == IR_STR:
        sv: int = gen_expr(m, f, env, args[0])
        argv = e_call_rt(m, f, "pa_str_wrap_list", "list[str]", [sv])
        # stage0 push_temp（不进 fresh_vregs）→ 写槽走 retain 而非 take。
        rc_temp_push_borrowed(m, f, argv)
    else:
        if aty != "unknown" and ty_is_list_ty(aty) == 0 and ty_is_tuple_ty(aty) == 0:
            unsup("subprocess.run() expects a str or a list of str")
        argv = gen_expr(m, f, env, args[0])
    if len(args) > 1:
        unsup("subprocess.run() 的其余参数要用关键字传（capture_output= / stdout= 等）")
    capture: int = e_const_bool(m, f, 0)
    textv: int = e_const_bool(m, f, 0)
    timeout: int = e_const_float(m, f, -1.0)
    checkv: int = e_const_bool(m, f, 0)
    shell: int = e_const_bool(m, f, 0)
    cwd: int = e_const_str(m, f, intern_str(m, ""))
    in_mode: int = e_const_int(m, f, 0)
    out_mode: int = e_const_int(m, f, 0)
    err_mode: int = e_const_int(m, f, 0)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab[0:8] == "keyword ":
            kn: str = lab[8:len(lab) - 1]
            vn: Node = n.groups[j].kids[0]
            vt: str = expr_type(m, env, vn)
            if kn == "capture_output":
                capture = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
            elif kn == "text":
                textv = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
            elif kn == "timeout":
                timeout = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_FLOAT)
            elif kn == "check":
                checkv = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
            elif kn == "shell":
                shell = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
            elif kn == "cwd":
                if vt == IR_NONE:
                    gen_expr(m, f, env, vn)
                    cwd = e_const_str(m, f, intern_str(m, ""))
                else:
                    cwd = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_STR)
            elif kn == "stdin":
                in_mode = sp_stream_mode(m, f, env, vn)
            elif kn == "stdout":
                out_mode = sp_stream_mode(m, f, env, vn)
            elif kn == "stderr":
                err_mode = sp_stream_mode(m, f, env, vn)
            else:
                unsup("subprocess.run() got an unexpected keyword argument '" + kn + "'")
        j += 1
    flags: int = capture
    one: int = e_const_int(m, f, 1)
    flags = e_bin(m, f, "or", flags, e_bin(m, f, "shl", textv, one))
    two: int = e_const_int(m, f, 2)
    flags = e_bin(m, f, "or", flags, e_bin(m, f, "shl", checkv, two))
    three: int = e_const_int(m, f, 3)
    flags = e_bin(m, f, "or", flags, e_bin(m, f, "shl", shell, three))
    modes: int = sp_field(m, f, in_mode, 0)
    modes = e_bin(m, f, "or", modes, sp_field(m, f, out_mode, 21))
    modes = e_bin(m, f, "or", modes, sp_field(m, f, err_mode, 42))
    rv: int = e_call_rt(m, f, "pa_subprocess_run", SP_CLS_TY, [argv, flags, timeout, cwd, modes])
    # stage0 push_temp（不进 fresh_vregs）：CompletedProcess 不是 def_heap 产物，
    # 赋给槽/全局时走 retain（pa_rc_inc），与 stage0 -O0 IR 逐字节一致。
    rc_temp_push_borrowed(m, f, rv)
    return rv


def sp_call_gen(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node) -> int:
    if sp_member(fn0) == "Popen":
        return sp_popen_gen(m, f, env, n)
    return sp_run_gen(m, f, env, n)
    if sp_member(fn0) == "Popen":
        return sp_popen_gen(m, f, env, n)
    return sp_run_gen(m, f, env, n)


def sp_member(fn0: Node) -> str:
    # callee `subprocess.X` 的成员名（非本模块形态返回 ""）。
    if fn0.kind != "BIN" or fn0.head[0:11] != "Attribute(.":
        return ""
    return fn0.head[11:len(fn0.head) - 1]


def sp_popen_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # stage0 lower_popen 的 -O0 IR 逐字节复刻（6 实参：argv/shell/cwd/modes）。
    args: list[Node] = maybe_grp(n, "args:")
    if len(args) != 1:
        unsup("subprocess.Popen() takes exactly one positional argument")
    aty: str = expr_type(m, env, args[0])
    argv: int = -1
    if aty == IR_STR:
        sv: int = gen_expr(m, f, env, args[0])
        argv = e_call_rt(m, f, "pa_str_wrap_list", "list[str]", [sv])
        rc_temp_push_borrowed(m, f, argv)
    else:
        if aty != "unknown" and ty_is_list_ty(aty) == 0:
            unsup("subprocess.Popen() expects a list of str or a str")
        argv = gen_expr(m, f, env, args[0])
    shell: int = e_const_bool(m, f, 0)
    cwd: int = e_const_str(m, f, intern_str(m, ""))
    in_mode: int = e_const_int(m, f, 0)
    out_mode: int = e_const_int(m, f, 0)
    err_mode: int = e_const_int(m, f, 0)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab[0:8] == "keyword ":
            kn: str = lab[8:len(lab) - 1]
            vn: Node = n.groups[j].kids[0]
            vt: str = expr_type(m, env, vn)
            if kn == "shell":
                shell = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_BOOL)
            elif kn == "cwd":
                if vt == IR_NONE:
                    gen_expr(m, f, env, vn)
                    cwd = e_const_str(m, f, intern_str(m, ""))
                else:
                    cwd = coerce(m, f, gen_expr(m, f, env, vn), vt, IR_STR)
            elif kn == "stdin":
                in_mode = sp_stream_mode(m, f, env, vn)
            elif kn == "stdout":
                out_mode = sp_stream_mode(m, f, env, vn)
            elif kn == "stderr":
                err_mode = sp_stream_mode(m, f, env, vn)
            elif kn == "text":
                # PyAdamas 的 subprocess 始终返回文本：text 只做求值。
                gen_expr(m, f, env, vn)
            else:
                unsup("subprocess.Popen() got an unexpected keyword argument '" + kn + "'")
        j += 1
    rv: int = e_call_rt(m, f, "pa_popen_new", SP_POPEN_TY, [argv, shell, cwd, in_mode, out_mode, err_mode])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def sp_popen_meth_ret(attr: str) -> str:
    if attr == "wait":
        return IR_INT
    if attr == "communicate":
        return "tuple[str, str]"
    if attr == "kill" or attr == "terminate" or attr == "send_signal":
        return IR_NONE
    unsup("Popen has no method '" + attr + "'")
    return ""


def sp_popen_meth(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # stage0 method_native.cpp 的 Popen 方法分支（wait/communicate/kill/terminate/
    # send_signal）；返回类型见 sp_popen_meth_ret。
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    if attr == "wait":
        if len(args) != 0:
            unsup("Popen.wait() takes only the timeout keyword")
        to: int = e_const_float(m, f, -1.0)
        j: int = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab[0:8] == "keyword ":
                kn: str = lab[8:len(lab) - 1]
                vn: Node = n.groups[j].kids[0]
                if kn == "timeout":
                    to = coerce(m, f, gen_expr(m, f, env, vn), expr_type(m, env, vn), IR_FLOAT)
                else:
                    unsup("Popen.wait() got an unexpected keyword argument '" + kn + "'")
            j += 1
        return e_call_rt(m, f, "pa_popen_wait", IR_INT, [recv, to])
    if attr == "communicate":
        if len(args) != 0:
            unsup("Popen.communicate() takes only the input keyword")
        inv: int = e_const_str(m, f, intern_str(m, ""))
        j2: int = 0
        while j2 < len(n.groups):
            lab2: str = n.groups[j2].label
            if lab2[0:8] == "keyword ":
                kn2: str = lab2[8:len(lab2) - 1]
                vn2: Node = n.groups[j2].kids[0]
                if kn2 == "input":
                    inv = coerce(m, f, gen_expr(m, f, env, vn2), expr_type(m, env, vn2), IR_STR)
                else:
                    unsup("Popen.communicate() got an unexpected keyword argument '" + kn2 + "'")
            j2 += 1
        rv: int = e_call_rt(m, f, "pa_popen_communicate", "tuple[str, str]", [recv, inv])
        rc_temp_push_borrowed(m, f, rv)
        return rv
    if attr == "kill" or attr == "terminate":
        if len(args) != 0:
            unsup("Popen." + attr + "() takes no arguments")
        if attr == "kill":
            e_call_rt_void(m, f, "pa_popen_kill", [recv])
        else:
            e_call_rt_void(m, f, "pa_popen_terminate", [recv])
        return e_const_none(m, f)
    if attr == "send_signal":
        if len(args) != 1:
            unsup("Popen.send_signal() takes exactly one argument")
        sv2: int = coerce(m, f, gen_expr(m, f, env, args[0]), expr_type(m, env, args[0]), IR_INT)
        e_call_rt_void(m, f, "pa_popen_send_signal", [recv, sv2])
        return e_const_none(m, f)
    unsup("Popen has no method '" + attr + "'")
    return e_const_none(m, f)
