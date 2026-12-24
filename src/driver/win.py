# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_win.py —— 通用目标汇编/链接/运行期定位与 CLI --target 助手。
# 顺序契约：pc_mod.py → pc_win.py → pc_native.py（位于模块链之后，不切断 Native 类体）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──


def cli_target_is_win64(target: str) -> int:
    return target_spec(target).abi.win64


def cli_target_opt(args: list[str], idx: int, out_tgt: list[str]) -> int:
    # 解析 --target=<t>（返回 1）或 --target <t>（返回 2）；非此选项返回 0；错误返回负数。
    a: str = args[idx]
    val: str = ""
    step: int = 0
    if len(a) >= 9 and a.startswith("--target="):
        val = a[9:len(a)]
        step = 1
    elif a == "--target":
        if idx + 1 >= len(args):
            cli_need_value(a)
            return -2
        val = args[idx + 1]
        step = 2
    else:
        return 0
    norm: str = normalize_target_name(val)
    if norm == "":
        cli_err("unknown target '" + val + "' (expected " + target_names_text() + ")")
        return -1
    out_tgt[0] = norm
    return step


def cli_default_out_for(src: str, target: str, compile_only: bool) -> str:
    spec: TargetSpec = target_spec(target)
    stem: str = cli_default_out(src)
    if compile_only:
        return stem + spec.obj_suffix
    return stem + spec.exe_suffix


def cli_target_cc(spec: TargetSpec) -> str:
    v: str = cli_env(spec.cc_env)
    if v != "":
        return v
    if os.name == "nt":
        if spec.cc_env_win != "" and spec.cc_env_win != spec.cc_env:
            cc: str = cli_env(spec.cc_env_win)
            if cc != "":
                return cc
        return spec.cc_default_win
    return spec.cc_default_unix


def cli_target_find_rt(spec: TargetSpec) -> tuple[str, int]:
    if spec.strict_runtime_env == 1:
        env_rt: str = cli_env(spec.runtime_env)
        if env_rt != "":
            if os.path.exists(env_rt):
                return (env_rt, 0)
            cli_err("target '" + spec.name + "' 缺少 " + spec.runtime_label +
                    " (missing runtime object): " + env_rt)
            return ("", 1)
        rt: str = cli_find_obj([spec.runtime_env_alt], spec.runtime_names)
        if rt == "" and len(spec.runtime_min_names) > 0:
            rt = cli_find_obj([], spec.runtime_min_names)
        if rt == "":
            cli_err("target '" + spec.name + "' 缺少 " + spec.runtime_label +
                    " (missing runtime object); build " + spec.runtime_names[0] +
                    " or set " + spec.runtime_env)
            return ("", 1)
        return (rt, 0)
    envs: list[str] = []
    if spec.runtime_env != "":
        envs.append(spec.runtime_env)
    if spec.runtime_env_alt != "":
        envs.append(spec.runtime_env_alt)
    rt = cli_find_obj(envs, spec.runtime_names)
    if rt == "":
        cli_err("target '" + spec.name + "' 缺少 " + spec.runtime_label +
                " (missing runtime object); set " + spec.runtime_env)
        return ("", 1)
    return (rt, 0)


def cli_shq_win(s: str) -> str:
    return '"' + s.replace('"', '\\"') + '"'


def cli_win_wrap_cmd(cmd: str) -> str:
    if os.name == "nt" and len(cmd) > 0 and cmd.startswith('"'):
        return '"' + cmd + '"'
    return cmd


def cli_tmp_base_win() -> str:
    for name in ["TMPDIR", "TEMP", "TMP"]:
        v: str = cli_env(name)
        if v != "" and os.path.isdir(v):
            return v
    la: str = cli_env("LOCALAPPDATA")
    if la != "" and os.path.isdir(la + "/Temp"):
        return la + "/Temp"
    return os.getcwd()


def cli_exe_dir() -> str:
    ed: str = os.path.dirname(cli_exe_path())
    if ed == "":
        rp: str = os.path.realpath(cli_exe_path())
        ed = os.path.dirname(rp)
    if ed == "":
        return "."
    return ed


def cli_batch_one_win(fields: list[str]) -> int:
    cmd: str = cli_shq(sys.argv[0]) + " build " + cli_shq(fields[0]) + " -o " + cli_shq(fields[2]) + " " + cli_shq(fields[1])
    return cli_sys_rc(os.system(cli_win_wrap_cmd(cmd)))


def cli_target_assemble(spec: TargetSpec, sp: str, op: str) -> int:
    as_bin: str = cli_env(spec.as_env)
    cmd: str = ""
    if as_bin != "":
        cmd = as_bin + " -o " + cli_shq(op) + " " + cli_shq(sp)
    elif spec.as_default != "":
        cmd = spec.as_default + " -o " + cli_shq(op) + " " + cli_shq(sp)
    else:
        cmd = cli_target_cc(spec) + " -c -o " + cli_shq(op) + " " + cli_shq(sp)
    w: int = os.system(cli_win_wrap_cmd(cmd))
    if w != 0:
        cli_err("target '" + spec.name + "' assembler failed" + CLI_NL + "       command: " + cmd)
        return 1
    return 0


def cli_assemble_for(sp: str, op: str, build: BuildContext) -> int:
    spec: TargetSpec = target_spec(build.target)
    if spec.name == TARGET_SYSV.name:
        return cli_assemble(sp, op)
    return cli_target_assemble(spec, sp, op)


def cli_has_non_ascii(s: str) -> bool:
    i: int = 0
    while i < len(s):
        if ord(s[i]) > 127:
            return True
        i += 1
    return False


def cli_target_link(spec: TargetSpec, objs: list[str], out: str, rt: str,
                    td: str, build: BuildContext) -> int:
    # 英文 locale 下 MinGW ld 的 ANSI 命令行无法表示非 ASCII 输出路径；
    # 输出路径含非 ASCII 且临时目录为 ASCII 时先链到 td/prog.exe，再用宽字符 os.rename 改名。
    link_out: str = out
    staged: int = 0
    if os.name == "nt" and cli_has_non_ascii(out) == True and cli_has_non_ascii(td) == False:
        link_out = td + "/prog.exe"
        staged = 1
    ob: str = ""
    i: int = 0
    while i < len(objs):
        ob = ob + " " + cli_shq(objs[i])
        i += 1
    for item in build.links:
        if item in CABI_GLUE:
            ob += " " + cli_shq(build.lower.stdlib + "/" + item)
        elif not item.startswith("-l"):
            ob += " " + cli_shq(item)
    libs: str = ""
    for lib in build.links:
        # MinGW links its CRT implicitly and has no separate libc import library.
        if lib[0:2] == "-l" and (lib != "-lc" or spec.abi.win64 == 0):
            libs += " " + cli_shq(lib)
    rt_flag: str = " "
    if spec.link_init_symbol != "" and len(rt) > 2 and rt[len(rt) - 2:len(rt)] == ".a":
        rt_flag += "-u " + spec.link_init_symbol + " "
    rt_flag += cli_shq(rt)
    tail: str = ""
    for lib in spec.link_libs:
        tail += " " + cli_shq(lib)
    if spec.link_stack != "":
        tail += " " + spec.link_stack
    cmd: str = cli_target_cc(spec) + " -o " + cli_shq(link_out) + ob + rt_flag + libs + tail
    w: int = os.system(cli_win_wrap_cmd(cmd))
    if w != 0:
        cli_err("target '" + spec.name + "' link failed" + CLI_NL + "       command: " + cmd)
        return 1
    if staged == 1:
        os.rename(link_out, out)
    return 0


def cli_link_for(objs: list[str], out: str, rt: str, asan: bool, td: str, build: BuildContext) -> int:
    spec: TargetSpec = target_spec(build.target)
    if spec.name == TARGET_SYSV.name:
        return cli_link(objs, out, rt, asan, td, build)
    return cli_target_link(spec, objs, out, rt, td, build)


def cli_run_target(binpath: str, pargs: list[str], target: str) -> int:
    spec: TargetSpec = target_spec(target)
    if spec.runner != "" and (spec.runner != "wine" or os.name != "nt"):
        cmd: str = spec.runner + " " + cli_shq(binpath)
        i: int = 0
        while i < len(pargs):
            cmd = cmd + " " + cli_shq(pargs[i])
            i += 1
        return cli_sys_rc(os.system(cmd))
    return cli_run_prog(binpath, pargs)
