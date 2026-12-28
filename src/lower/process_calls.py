# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# subprocess.run high-frequency subset.
# lower_subprocess_run (argv normalization + default constants + keyword evaluation in
# source order + flags/modes bit packing + call.rt with 7 args, including input/env) and
# CompletedProcess attribute reads (pa_subprocess_returncode/_stdout/_stderr). Runtime tables
# are appended to existing lower_native/lower_natcls table objects (this shard is at the end
# of lower, tables already defined); dispatch wiring is in lower_natcls callee/attr helpers.
#
# Key conventions (byte-exact with reference -O0):
#   * argv: str arg -> pa_str_wrap_list (single-element list into temp stack); list/tuple/unknown
#     passed through (tuple has list layout). Other static types fail closed.
#   * Default constants emitted in reference code order: capture/text/check/shell=False,
#     timeout=-1.0, cwd="", stdin/stdout/stderr mode=0.
#   * Keywords evaluated in source order (capture_output/text/timeout/check/shell/cwd/stdin/stdout/
#     stderr/input/env); stream value: None->0, file->pa_file_fileno, others coerce int;
#     input/env omitted or None passes a NULL pointer, else evaluated once and passed as heap pointer.
#   * flags bits 0..3 = capture_output/text/check/shell; modes fields mask & 0x1FFFFF then shift
#     0/21/42 (negative values keep high bits masked, matching reference).
#   * Result type subprocess.CompletedProcess (reference type_name), push_temp after call.rt.


# Runtime table wiring: native constants (PIPE/STDOUT/DEVNULL match CPython values) + native class attribute getters.
MOD_CONSTS += [
    "subprocess|PIPE|int|i-1",
    "subprocess|STDOUT|int|i-2",
    "subprocess|DEVNULL|int|i-3",
]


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
    # Return type aliases in tables ('|' is row separator; Optional text uses placeholder).
    if t == "opt_match":
        return "re.Match | None"
    if t == "opt_int":
        return "int | None"
    if t == "opt_str":
        return "str | None"
    return t


def sp_is_member(mod: str, member: str) -> bool:
    # subprocess module members handled by this shard (run and minimal Popen surface).
    if mod == "subprocess" and (member in ("run", "Popen")):
        return True
    return False


def sp_call_ret(m: IrMod, env: Env, n: Node, fn0: Node) -> str:
    if sp_member(fn0) == "Popen":
        return SP_POPEN_TY
    return SP_CLS_TY


def sp_stream_mode(m: IrMod, f: IrFn, env: Env, e: Node) -> int:
    # subprocess_stream: None->0 (inherit); file->fileno; unknown rejected; others coerce to
    # int (PIPE=-1/STDOUT=-2/DEVNULL=-3 are compile-time int constants).
    t: str = expr_type(m, env, e)
    if t == IR_NONE:
        gen_expr(m, f, env, e)
        return e_const_int(m, f, 0)
    if t == IR_FILE:
        fv: int = gen_expr(m, f, env, e)
        return e_call_rt(m, f, "pa_file_fileno", IR_INT, [fv])
    if t == "unknown":
        unsup("subprocess.run() stdin/stdout/stderr must be None/PIPE/STDOUT/DEVNULL or a file object (static type unknown)")
        return e_const_int(m, f, 0)
    v: int = gen_expr(m, f, env, e)
    return coerce(m, f, v, t, IR_INT)


def sp_field(m: IrMod, f: IrFn, v: int, shift: int) -> int:
    # Mode field: mask to 21 bits then shift left (negative values keep high bits masked, matching reference).
    mask: int = e_const_int(m, f, 2097151)
    masked: int = e_bin(m, f, "and", v, mask)
    if shift == 0:
        return masked
    sh: int = e_const_int(m, f, shift)
    return e_bin(m, f, "shl", masked, sh)


def sp_run_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Byte-exact -O0 IR reproduction of lower_subprocess_run.
    args: list[Node] = maybe_grp(n, "args:")
    if not args:
        unsup("subprocess.run() needs an argument list")
    aty: str = expr_type(m, env, args[0])
    argv: int = -1
    if aty == IR_STR:
        sv: int = gen_expr(m, f, env, args[0])
        argv = e_call_rt(m, f, "pa_str_wrap_list", "list[str]", [sv])
        # push_temp (not fresh_vregs) -> slot stores retain instead of take.
        rc_temp_push_borrowed(m, f, argv)
    else:
        if aty != "unknown" and ty_is_list_ty(aty) == 0 and ty_is_tuple_ty(aty) == 0:
            unsup("subprocess.run() expects a str or a list of str")
        argv = gen_expr(m, f, env, args[0])
    if len(args) > 1:
        unsup("subprocess.run() remaining arguments must be passed by keyword (capture_output= / stdout=, etc.)")
    capture: int = e_const_bool(m, f, 0)
    textv: int = e_const_bool(m, f, 0)
    timeout: int = e_const_float(m, f, -1.0)
    checkv: int = e_const_bool(m, f, 0)
    shell: int = e_const_bool(m, f, 0)
    cwd: int = e_const_str(m, f, intern_str(m, ""))
    in_mode: int = e_const_int(m, f, 0)
    out_mode: int = e_const_int(m, f, 0)
    err_mode: int = e_const_int(m, f, 0)
    # Omitted input/env pass a NULL pointer; non-None evaluates once and passes a heap pointer.
    input_v: int = e_const_int(m, f, 0)
    env_v: int = e_const_int(m, f, 0)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab.startswith("keyword "):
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
            elif kn == "input":
                if vt == IR_NONE:
                    gen_expr(m, f, env, vn)
                    input_v = e_const_int(m, f, 0)
                elif vt == IR_STR or vt == "bytes":
                    # str and bytes share the PyAdamasStr layout; C writes len bytes;
                    # unknown static type cannot guarantee a string, so fail closed.
                    input_v = gen_expr(m, f, env, vn)
                else:
                    unsup("subprocess.run() input must be str/bytes or None")
            elif kn == "env":
                if vt == IR_NONE:
                    gen_expr(m, f, env, vn)
                    env_v = e_const_int(m, f, 0)
                elif ty_is_dict_ty(vt):
                    env_v = gen_expr(m, f, env, vn)
                else:
                    unsup("subprocess.run() env must be dict[str, str] or None")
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
    rv: int = e_call_rt(m, f, "pa_subprocess_run", SP_CLS_TY, [argv, flags, timeout, cwd, modes, input_v, env_v])
    # push_temp (not fresh_vregs): CompletedProcess is not a def_heap product, so slot/global
    # assignment retains (pa_rc_inc), matching -O0 IR byte-for-byte.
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
    # Member name for callee `subprocess.X` ("" for non-subprocess forms).
    if not is_attribute_expr(fn0):
        return ""
    return fn0.head[11:len(fn0.head) - 1]


def sp_popen_gen(m: IrMod, f: IrFn, env: Env, n: Node) -> int:
    # Popen constructor lowering: argv/shell/cwd + packed stream modes + env (5 C args).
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
    env_v: int = e_const_int(m, f, 0)
    j: int = 0
    while j < len(n.groups):
        lab: str = n.groups[j].label
        if lab.startswith("keyword "):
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
                # PyAdamas subprocess always returns text: text is only evaluated.
                gen_expr(m, f, env, vn)
            elif kn == "env":
                if vt == IR_NONE:
                    gen_expr(m, f, env, vn)
                    env_v = e_const_int(m, f, 0)
                elif ty_is_dict_ty(vt):
                    env_v = gen_expr(m, f, env, vn)
                else:
                    unsup("subprocess.Popen() env must be dict[str, str] or None")
            else:
                unsup("subprocess.Popen() got an unexpected keyword argument '" + kn + "'")
        j += 1
    # Pack three stream modes into one modes word (same as run) so the C entry takes <= 6 GP
    # integer registers (SysV 6 integer regs; backend native calls do not support SysV stack
    # args); env is appended last.
    modes: int = sp_field(m, f, in_mode, 0)
    modes = e_bin(m, f, "or", modes, sp_field(m, f, out_mode, 21))
    modes = e_bin(m, f, "or", modes, sp_field(m, f, err_mode, 42))
    rv: int = e_call_rt(m, f, "pa_popen_new", SP_POPEN_TY, [argv, shell, cwd, modes, env_v])
    rc_temp_push_borrowed(m, f, rv)
    return rv


def sp_popen_meth_ret(attr: str) -> str:
    if attr == "wait":
        return IR_INT
    if attr == "poll":
        # Returns int exit code or None: must use the unknown domain (None uses canonical box,
        # 0 is raw word); cannot use int (is None folds to False) or int|None (0 and None share word 0).
        return "unknown"
    if attr == "communicate":
        return "tuple[str, str]"
    if attr in ("kill", "terminate", "send_signal"):
        return IR_NONE
    unsup("Popen has no method '" + attr + "'")
    return ""


def sp_popen_meth(m: IrMod, f: IrFn, env: Env, n: Node, fn0: Node, attr: str) -> int:
    # Popen method branch (wait/communicate/poll/kill/terminate/send_signal);
    # return types in sp_popen_meth_ret.
    recv: int = gen_expr(m, f, env, fn0.kids[0])
    args: list[Node] = maybe_grp(n, "args:")
    if attr == "poll":
        if args or call_has_keywords(n):
            unsup("Popen.poll() takes no arguments")
        return e_call_rt(m, f, "pa_popen_poll", "unknown", [recv])
    if attr == "wait":
        if len(args) > 1:
            unsup("Popen.wait() takes at most one positional argument")
        to: int = e_const_float(m, f, -1.0)
        pos_to: bool = False
        kw_to: bool = False
        if len(args) == 1:
            pos_to = True
            to = coerce(m, f, gen_expr(m, f, env, args[0]), expr_type(m, env, args[0]), IR_FLOAT)
        j: int = 0
        while j < len(n.groups):
            lab: str = n.groups[j].label
            if lab.startswith("keyword "):
                kn: str = lab[8:len(lab) - 1]
                vn: Node = n.groups[j].kids[0]
                if kn == "timeout":
                    if pos_to or kw_to:
                        unsup("Popen.wait() got multiple values for argument 'timeout'")
                    kw_to = True
                    to = coerce(m, f, gen_expr(m, f, env, vn), expr_type(m, env, vn), IR_FLOAT)
                else:
                    unsup("Popen.wait() got an unexpected keyword argument '" + kn + "'")
            j += 1
        return e_call_rt(m, f, "pa_popen_wait", IR_INT, [recv, to])
    if attr == "communicate":
        if len(args) > 1:
            unsup("Popen.communicate() takes at most one positional argument")
        inv: int = e_const_str(m, f, intern_str(m, ""))
        pos_in: bool = False
        kw_in: bool = False
        if len(args) == 1:
            pos_in = True
            av: int = gen_expr(m, f, env, args[0])
            aty: str = expr_type(m, env, args[0])
            if aty == "bytes":
                inv = av
            else:
                inv = coerce(m, f, av, aty, IR_STR)
        j2: int = 0
        while j2 < len(n.groups):
            lab2: str = n.groups[j2].label
            if lab2.startswith("keyword "):
                kn2: str = lab2[8:len(lab2) - 1]
                vn2: Node = n.groups[j2].kids[0]
                if kn2 == "input":
                    if pos_in or kw_in:
                        unsup("Popen.communicate() got multiple values for argument 'input'")
                    kw_in = True
                    aty2: str = expr_type(m, env, vn2)
                    if aty2 == "bytes":
                        inv = gen_expr(m, f, env, vn2)
                    else:
                        inv = coerce(m, f, gen_expr(m, f, env, vn2), aty2, IR_STR)
                else:
                    unsup("Popen.communicate() got an unexpected keyword argument '" + kn2 + "'")
            j2 += 1
        rv: int = e_call_rt(m, f, "pa_popen_communicate", "tuple[str, str]", [recv, inv])
        rc_temp_push_borrowed(m, f, rv)
        return rv
    if attr in ("kill", "terminate"):
        if args:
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
