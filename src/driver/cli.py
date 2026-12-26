# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_cli.py ——新增段：自举编译器的用户 CLI（build/run/asm/check/deps/--help）。
# 顺序契约：pc_base.py → pc_irfast.py → pc_cli.py → pc_native.py → pa_compiler.py → pc_tail.py
# （注意：class Native 的类体跨 pc_native.py -> pa_compiler.py 两段，本段只能插在 pc_native 之前。
#  各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
#
# CLI（docs/arch/166-r72-selfhost-cli.md）：让 seed（stage0 编 L5 得到的自举二进制）
# 能当 pyadamas 前端用：
#   build [-O0|-O2|-O3] [-o out] [--asan] <src.py>    canonical 发射 .s -> as/cc 链出可执行
#   run   [-O0|-O2|-O3] [--asan] <src.py> [args...]   编译到临时目录 -> 执行 -> 透传返回码
#   asm   [-O0|-O2|-O3] [-o out.s] <src.py>           .s 写文件（缺省 stdout）
#   check <src.py>                            可编译性 fail-closed 检查（不支持 -> 非零 + stderr）
#   deps  [--json] [-o out] [<src.py>]        version/target 等确定性 JSON（发布脚本依赖）
#   --help / -h、--version / -V
# 兼容：<src.py> <out.s> [--mode=...]、batch 仍走原 pa_compiler 主路径（本段返回 -1 让位）。
#
# 关键实现约束（本文件被 stage0 编进 seed、又被 seed 编进 stage2，必须落在 pa 子集内）：
#   * as/cc 走 os.system（runtime 提供 pa_os_system；返回裸 wait status，按 WIFEXITED 解码）；
#   * rt.o 定位：$PYADAMAS_RT_O / $BOOTSTRAP_RT_O → 编译器同目录 → 上两级/lib/pyadamas → cwd；
#   * 未知选项/不支持档位一律非零退出（不静默忽略；-O1/-Os/-Ofast 当前 fail-closed，留给回退层）；
#   * 不改 canonical 发射路径：仍复用同一套 lower/IR/asm 发射链。

import os
import sys
#cimport _pa_jobs as pa_jobs

CLI_NL: str = chr(10)


# ── CLI 基础工具 ────────────────────────────────────────────────────────

def cli_shq(s: str) -> str:
    if os.name == "nt":
        return cli_shq_win(s)
    return "'" + s.replace("'", "'\\''") + "'"


def cli_rm(p: str) -> None:
    # 删前判存在：pa_os_remove 失败会抛 OSError（清理路径不该因此挂掉）。
    if os.path.exists(p):
        os.remove(p)


def cli_env(name: str) -> str:
    # os.getenv 的静态类型是 str | None；这里收窄成 "" == 未设置（pa 子集的
    # Optional 收窄只认「if v == None: return」形态，不能写成 v != None and v != ""，
    # 否则类型检查器会把 v 当 str 用——实测 --asan 下 NULL->len 会 SIGSEGV）。
    v = os.getenv(name)
    if v == None:
        return ""
    return v


def cli_rmdir(d: str) -> None:
    if os.path.isdir(d):
        os.rmdir(d)


def cli_err(msg: str) -> None:
    sys.stderr.write("pyadamas: error: " + msg + CLI_NL)


def cli_unknown_opt(a: str) -> int:
    # 122 §4 B1 的静默忽略教训：未知参数必须非零退出。
    cli_err("unknown option '" + a + "'")
    return 2


def cli_need_value(a: str) -> int:
    cli_err("option '" + a + "' requires a value")
    return 2


def cli_opt_level(build: BuildContext, a: str) -> bool:
    if a not in ("-O0", "-O2", "-O3"):
        return False
    build.set_level(a[2:])
    return True


def cli_bad_opt_level(a: str) -> int:
    cli_err("option '" + a + "' not supported by the selfhost frontend (use -O0, -O2 or -O3)")
    return 3


def cli_sys_rc(w: int) -> int:
    if os.name == "nt":
        return 127 if w < 0 else w
    if w < 0:
        return 127
    sig: int = w & 127
    if sig != 0:
        return 128 + sig
    return w >> 8


def cli_usage() -> int:
    # 旧 pa_compiler CLI 的 usage（保持原输出/退出码，供 not-a-subcommand 的路径使用）。
    sys.stderr.write("usage: pa_compiler <src.py> <out.s> [--stats] " +
                     "[--mode=native|canonical|auto] " +
                     "[--opt=fold|inline|licm|ifconv|ilv|bce|all|pipe|pipe3|none] " +
                     "[--opt-level=1|2|3] [--opt-report] [--opt-strict] [--emit-level=o0|o2]" + CLI_NL +
                     "       pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]" + CLI_NL +
                     "       pa_compiler build [-O0|-O2|-O3] [-o out] [--asan] <src.py>" + CLI_NL +
                     "       pa_compiler run [-O0|-O2|-O3] <src.py> [args...]" + CLI_NL +
                     "       pa_compiler asm [-O0|-O2|-O3] [-o out.s] <src.py> | check [-O0|-O2|-O3] <src.py> | deps [--json]" + CLI_NL)
    return 2


def cli_write_lines(lines: list[str]) -> None:
    if lines:
        sys.stdout.write(CLI_NL.join(lines) + CLI_NL)


def cli_help_lines() -> list[str]:
    return [
        "pyadamas " + cli_compiler_version() + "（selfhost 自举前端）",
        "",
        "usage: pyadamas <command> [options] <file.py>",
        "",
        "commands:",
        "  build [-O0|-O2|-O3] [-o out] [--asan] <src.py>   编译并链接成可执行文件（缺省输出 = src 去 .py）",
        "  build-batch   常驻批编译：每行 -O0、-O2 或 -O3、源文件、输出路径（Tab 分隔），逐行返回状态码",
        "  run   [-O0|-O2|-O3] [--asan] <src.py> [args...]  编译、链接并运行（程序参数原样透传；返回码透传）",
        "  asm   [-O0|-O2|-O3] [-o out.s] <src.py>          输出 canonical 汇编（缺省 stdout）",
        "  check [-O0|-O2|-O3] <src.py>                     可编译性检查：不支持的结构 -> 非零退出 + 诊断",
        "  deps  [--json] [-o out] [<src.py>]       输出确定性 JSON（compiler.version/target 等）",
        "  check/asm --diagnostics=json     以 JSON 行输出源码诊断",
        "",
        "global:",
        "  --target=<t>      " + target_names_text() + " (arm64: Linux scalar subset)",
        "  -O0|-O2|-O3       优化档位（默认 -O0；-O3 为 O2 管线 inline 后加 escape）",
        "  --help, -h        本帮助",
        "  --version, -V     版本号",
        "",
        "legacy（保留给既有 harness/自举链）:",
        "  <src.py> <out.s> [--stats] [--mode=native|canonical|auto] [--opt=...] ...",
        "    legacy 选项：--opt-level=1|2|3（O3 完整档）；--opt=pipe3 为 O3 完整别名；--lower-opt=N 仅调降级",
        "  batch <src.py> <out.s> [<src.py> <out.s> ...]",
        "",
        "environment:",
        "  PYADAMAS_RT_O / PYADAMAS_RT_ASAN_O  运行时对象（rt.o / rt_asan.o）路径；缺省找编译器同目录",
        "  PYADAMAS_AS / PYADAMAS_CC           汇编器/链接器命令（缺省 as / cc）",
        "  PYADAMAS_ARM64_CC / PYADAMAS_ARM64_RT  Linux AArch64 工具链及 rt_arm64.o",
        "  PYADAMAS_CC_FLAGS                   as/cc 共用的额外 flag（与 C++ 驱动同义）",
        "  PYADAMAS_LINKER=lld                仅最终链接使用 PATH 中的 ld.lld（单线程；默认由 cc 决定）",
        "  PYADAMAS_CODEGEN_JOBS               Linux 单体 -O0 后端进程数（1–8，默认 1）",
        "  PYADAMAS_PASS_LIMIT                 只运行入口默认优化管线前 N 遍（-O2/-O3；长度随计划变化）",
        "  PYADAMAS_PARALLEL_PARSE=1           大文件并行词法和语法分析（共享进程预算）",
        "  PYADAMAS_PARALLEL_LOWER=1           并行降级大型模块的独立函数和方法（复用进程预算）",
        "  PYADAMAS_CODEGEN_TRACE=1            记录实际降级与发射进程数、函数数",
        "  PYADAMAS_VERSION                    deps --json 的版本覆盖（缺省按 CHANGELOG.md 首条版本）",
        "  PYADAMAS_STDLIB_DIR                 标准库 .py、受支持的 .cpya 声明及配套 C 源文件目录",
        "  TMPDIR                              run/build 临时目录的父目录（缺省 /tmp）",
    ]


def cli_compiler_version() -> str:
    # 版本单一事实来源 = CHANGELOG.md 首条 "## [x.y]"（与 CMakeLists 的 configure 期口径一致）。
    # 发布脚本/安装布局可显式给 PYADAMAS_VERSION；找不到时回 "dev"（不猜）。
    envc: str = cli_env("PYADAMAS_VERSION")
    if envc != "":
        return envc
    d: str = os.getcwd()
    i: int = 0
    while i < 6:
        p: str = d + "/CHANGELOG.md"
        if os.path.exists(p):
            v: str = cli_version_from_file(p)
            if v != "":
                return v
        nd: str = os.path.dirname(d)
        if nd == d or nd == "":
            break
        d = nd
        i += 1
    return "dev"


def cli_version_from_file(p: str) -> str:
    f = open(p, "r")
    txt: str = f.read()
    f.close()
    for line in txt.split(CLI_NL):
        if line.startswith("## ["):
            end: int = line.find("]")
            if end > 4:
                return line[4:end]
    return ""


# ── 临时目录 / 运行时对象 / as+cc ──────────────────────────────────────

def cli_tmp_base() -> str:
    if os.name == "nt":
        return cli_tmp_base_win()
    t: str = cli_env("TMPDIR")
    if t != "":
        return t
    return "/tmp"


def cli_tmp_dir(tag: str) -> str:
    td: str = cli_tmp_base() + "/pyadamas-sh-" + tag + "-" + str(os.getpid())
    os.makedirs(td, True)
    return td


def cli_tmp_clean(td: str) -> None:
    cli_rm(td + "/prog.s")
    cli_rm(td + "/prog.s.ir")
    cli_rm(td + "/prog.o")
    cli_rm(td + "/prog.bin")
    cli_rm(td + "/prog.exe")
    cli_rmdir(td)


def cli_exe_path() -> str:
    # 自举 lower 不建模 sys.executable（pa 子集只支持 sys.argv/exit/std*），用 argv[0]；
    # 发布包把 rt.o 放在二进制同目录时 dirname(argv[0]) 即可命中。
    return sys.argv[0]


def cli_find_obj(envs: list[str], names: list[str]) -> str:
    # 环境变量的优先级高于安装目录；每个目录内按候选名顺序查找。
    for key in envs:
        override: str = cli_env(key)
        if override and os.path.exists(override):
            return override
    ed: str = cli_exe_dir()
    dirs: list[str] = [ed, ed + "/..", ed + "/../lib/pyadamas", ed + "/../share/pyadamas/lib",
                       os.getcwd()]
    for directory in dirs:
        for name in names:
            candidate: str = directory + "/" + name
            if os.path.exists(candidate):
                return candidate
    return ""


def cli_find_rt(asan: bool) -> str:
    if asan:
        return cli_find_obj(["PYADAMAS_RT_ASAN_O"], ["rt_asan.o"])
    return cli_find_obj(["PYADAMAS_RT_O", "BOOTSTRAP_RT_O"], ["rt.o"])


def cli_as_cmd() -> str:
    v: str = cli_env("PYADAMAS_AS")
    if v != "":
        return v
    return "as"


def cli_cc_cmd() -> str:
    v: str = cli_env("PYADAMAS_CC")
    if v != "":
        return v
    return "cc"


def cli_cc_flags() -> str:
    v: str = cli_env("PYADAMAS_CC_FLAGS")
    if v != "":
        return " " + v
    return ""


def cli_assemble(sp: str, op: str) -> int:
    # 与 cpp-final:src/driver/build_unit.cpp assemble_object 同口径：无额外 flag 时直调
    # "as --64 -c"；有 PYADAMAS_CC_FLAGS（例如 -fsanitize=address）时退回 cc -c。
    flags: str = cli_cc_flags()
    if flags != "":
        cmd: str = cli_cc_cmd() + " -c -o " + cli_shq(op) + " " + cli_shq(sp) + flags
    else:
        cmd = cli_as_cmd() + " --64 -c -o " + cli_shq(op) + " " + cli_shq(sp)
        if cli_env("PYADAMAS_AS") == "":
            cmd = "exec " + cmd
    w: int = os.system(cmd)
    if w != 0:
        cli_err("assembler failed" + CLI_NL + "       command: " + cmd)
        return 1
    return 0


def cli_link(objs: list[str], out: str, rt: str, asan: bool, td: str, build: BuildContext) -> int:
    # 链接统一走 cc；direct-ld 仅在显式 link-plan 路径启用，产物语义不变。
    # objs = 入口 .o + 模块 .o 列表（模块编译链，见 cli_module_objects）。
    san: str = ""
    if asan:
        san = " -fsanitize=address"
    ob: str = ""
    for obj in objs:
        ob += " " + cli_shq(obj)
    # 链接项：路径/'.c' 原样给链接器；内置 glue 用本请求解析出的 stdlib 目录，
    # 不依赖 cwd。
    # Object and source arguments must precede the libraries they reference.
    for item in build.links:
        if item in CABI_GLUE:
            ob += " " + cli_shq(build.lower.stdlib + "/" + item)
        elif not item.startswith("-l"):
            ob += " " + cli_shq(item)
    for lib in build.links:
        if lib.startswith("-l"):
            ob += " " + cli_shq(lib)
    # Keep compiler driver startup files, ABI flags and runtime libraries.
    # Do not send linker-only options to assembly or the module cache.
    linker: str = cli_env("PYADAMAS_LINKER")
    link_flags: str = ""
    if linker != "":
        if linker != "lld" or cli_cc_flags().find("-fuse-ld=") >= 0:
            cli_err("PYADAMAS_LINKER expects lld and no conflicting -fuse-ld flag")
            return 2
        # An isolated corpus package can preflight the plain GCC/LLD link
        # once. Runtime, user objects and output always belong to this build.
        plan: str = cli_env("PYADAMAS_LINK_PLAN")
        if (plan != "" and not asan and len(build.links) == 0 and
                cli_env("PYADAMAS_CC") == "" and cli_cc_flags() == ""):
            direct: str = ("exec ld.lld -o " + cli_shq(out) + " " + cli_shq("@" + plan + "/pre") +
                           ob + " " + cli_shq(rt) + " " + cli_shq("@" + plan + "/post"))
            if os.system(direct) != 0:
                cli_err("link failed" + CLI_NL + "       command: " + direct)
                return 1
            return 0
        # Current rt_personality bounds its reverse TType lookup by the
        # function start. LLD normally puts the LSDA before text; place the
        # read-only exception table after text, as in the GNU default layout.
        layout: str = td + "/exceptions.ld"
        script = open(layout, "w")
        script.write("SECTIONS { .gcc_except_table : { *(.gcc_except_table .gcc_except_table.*) } }" + CLI_NL)
        script.write("INSERT AFTER .text;" + CLI_NL)
        script.close()
        link_flags = " -fuse-ld=lld -Wl,--threads=1 -Xlinker -T -Xlinker " + cli_shq(layout)
    cmd: str = (cli_cc_cmd() + " -o " + cli_shq(out) + " -Wl,--eh-frame-hdr" + san +
                cli_cc_flags() + link_flags + ob + " " + cli_shq(rt) + " -ldl -lm -lpthread")
    w: int = os.system(cmd)
    if linker == "lld":
        cli_rm(layout)
    if w != 0:
        cli_err("link failed" + CLI_NL + "       command: " + cmd)
        return 1
    return 0


# ── 编译入口（canonical 发射；错误口径与 C++ 版近似）───────────────────

def cli_compile_one(src: str, out_s: str, build: BuildContext) -> int:
    # 1 = 读文件失败（C++ E4005）；2 = 语言子集/语法不支持（legacy pa rc=2）。
    ctx: ModuleContext = ModuleContext(build, "")
    if not os.path.isfile(src):
        pc_report_failure(ctx, src, "cannot open file")
        return 1
    rc: int = 0
    try:
        rc = pc_compile_file(ctx, src, out_s, False)
    except ValueError as e:
        pc_report_failure(ctx, src, str(e))
        if not build.json_errors:
            sys.stderr.write("1 error" + CLI_NL)
        return 2
    return rc


# ── build ──────────────────────────────────────────────────────────────

def cli_default_out(src: str) -> str:
    n: int = len(src)
    if n > 3 and src[n - 3:n] == ".py":
        return src[0:n - 3]
    return src


def cli_compile_chain(src: str, sp: str, build: BuildContext) -> tuple[list[str], int]:
    return lto_chain_run(src, sp, build)


def cli_do_build(src: str, out: str, asan: bool, compile_only: bool, td: str, target: str, build: BuildContext) -> int:
    build.target = target
    lto_activate(build, target, asan, compile_only)
    if build.default_exit:
        build.lower.exit_elide = True
    spec: TargetSpec = target_spec(target)
    if asan and spec.asan_ok == 0:
        cli_err("target '" + spec.name + "' does not support --asan")
        return 2
    if compile_only:
        build.link_closure = 1
        if build.tags == 0 and tt_env() < 0 and os.path.isfile(src) and read_source(src).find("isinstance") >= 0:
            build.tags = 1
        rc0: int = cli_compile_one(src, td + "/prog.s", build)
        if rc0 != 0:
            return rc0
        return cli_assemble_for(td + "/prog.s", out, build)
    mo: tuple[list[str], int] = cli_compile_chain(src, td + "/prog.s", build)
    if mo[1] != 0:
        return mo[1]
    objs: list[str] = mo[0]
    rt: str = ""
    if spec.name == TARGET_SYSV.name:
        rt = cli_find_rt(asan)
        if rt == "":
            cli_err("cannot locate runtime object (rt.o" + ("/rt_asan.o" if asan else "") + ")" + CLI_NL +
                    "       searched $PYADAMAS_RT_O/$BOOTSTRAP_RT_O and the compiler directory" + CLI_NL +
                    "       set PYADAMAS_RT_O (or place rt.o next to the compiler)")
            return 1
    else:
        wrt: tuple[str, int] = cli_target_find_rt(spec)
        if wrt[1] != 0:
            return wrt[1]
        rt = wrt[0]
    rc = cli_assemble_for(td + "/prog.s", td + "/prog.o", build)
    if rc == 0:
        all_objs: list[str] = [td + "/prog.o"]
        for obj_p in objs:
            all_objs.append(obj_p)
        rc = cli_link_for(all_objs, out, rt, asan, td, build)
    return rc


def cli_cmd_build(args: list[str], start: int) -> int:
    request: BuildContext = cli_request()
    i: int = start
    out: str = ""
    src: str = ""
    asan: bool = False
    compile_only: bool = False
    tgt: list[str] = [pc_default_target()]
    while i < len(args):
        a: str = args[i]
        if a in ("-o", "--out"):
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        tstep: int = cli_target_opt(args, i, tgt)
        if tstep != 0:
            if tstep < 0:
                return 2
            i += tstep
            continue
        if a in ("-c", "--compile"):
            compile_only = True
            i += 1
            continue
        if cli_opt_level(request, a):
            i += 1
            continue
        if a in ("-O1", "-Os", "-Ofast"):
            return cli_bad_opt_level(a)
        if a == "--asan":
            asan = True
            i += 1
            continue
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        if src != "":
            cli_err("build: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("build: missing input file" + CLI_NL +
                "usage: pyadamas build [-O0|-O2|-O3] [-c] [--target=<t>] [-o out] [--asan] <src.py>")
        return 2
    if out == "":
        out = cli_default_out_for(src, tgt[0], compile_only)
    td: str = cli_tmp_dir("build")
    rc: int = cli_do_build(src, out, asan, compile_only, td, tgt[0], request)
    if request.lto_active != 0:
        lto_cleanup_tmp()
    cli_tmp_clean(td)
    return rc


# ── run ────────────────────────────────────────────────────────────────

def cli_run_prog(binpath: str, pargs: list[str]) -> int:
    quoted: list[str] = [cli_shq(arg) for arg in pargs]
    cmd: str = cli_shq(binpath)
    if quoted:
        cmd += " " + " ".join(quoted)
    w: int = os.system(cli_win_wrap_cmd(cmd))
    return cli_sys_rc(w)


def cli_cmd_run(args: list[str], start: int) -> int:
    request: BuildContext = cli_request()
    i: int = start
    src: str = ""
    asan: bool = False
    tgt: list[str] = [pc_default_target()]
    pargs: list[str] = []
    tail: bool = False
    while i < len(args):
        a: str = args[i]
        if tail:
            pargs.append(a)
            i += 1
            continue
        if a == "--":
            tail = True
            i += 1
            continue
        if src != "":
            # 任务口径：run <src.py> [args...] —— src 之后全部是程序参数（含 - 开头的）。
            pargs.append(a)
            i += 1
            continue
        tstep: int = cli_target_opt(args, i, tgt)
        if tstep != 0:
            if tstep < 0:
                return 2
            i += tstep
            continue
        if cli_opt_level(request, a):
            i += 1
            continue
        if a in ("-O1", "-Os", "-Ofast"):
            return cli_bad_opt_level(a)
        if a == "--asan":
            asan = True
            i += 1
            continue
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        src = a
        i += 1
    if src == "":
        cli_err("run: missing input file" + CLI_NL +
                "usage: pyadamas run [-O0|-O2|-O3] [--target=<t>] [--asan] <src.py> [args...]")
        return 2
    td: str = cli_tmp_dir("run")
    bin_out: str = td + "/" + target_spec(tgt[0]).run_name
    rc: int = cli_do_build(src, bin_out, asan, False, td, tgt[0], request)
    if rc == 0:
        rc = cli_run_target(bin_out, pargs, tgt[0])
    if request.lto_active != 0:
        lto_cleanup_tmp()
    cli_tmp_clean(td)
    return rc


# ── asm ────────────────────────────────────────────────────────────────

def cli_emit_to_stdout(sp: str) -> int:
    f = open(sp, "r")
    txt: str = f.read()
    f.close()
    sys.stdout.write(txt)
    return 0


def cli_cmd_asm(args: list[str], start: int) -> int:
    b_asm: BuildContext = cli_request()
    i: int = start
    out: str = ""
    src: str = ""
    tgt: list[str] = [pc_default_target()]
    while i < len(args):
        a: str = args[i]
        if a in ("-o", "--out"):
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        tstep: int = cli_target_opt(args, i, tgt)
        if tstep != 0:
            if tstep < 0:
                return 2
            i += tstep
            continue
        if a == "--diagnostics=json":
            b_asm.json_errors = True
            i += 1
            continue
        if cli_opt_level(b_asm, a):
            i += 1
            continue
        if a in ("-O1", "-Os", "-Ofast"):
            return cli_bad_opt_level(a)
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        if src != "":
            cli_err("asm: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("asm: missing input file" + CLI_NL +
                "usage: pyadamas asm [-O0|-O2|-O3] [--target=<t>] [-o out.s] <src.py>")
        return 2
    b_asm.target = tgt[0]
    if out != "":
        return cli_compile_one(src, out, b_asm)
    td: str = cli_tmp_dir("asm")
    rc: int = cli_compile_one(src, td + "/prog.s", b_asm)
    if rc == 0:
        rc = cli_emit_to_stdout(td + "/prog.s")
    cli_tmp_clean(td)
    return rc


# ── check ──────────────────────────────────────────────────────────────

def cli_cmd_check(args: list[str], start: int) -> int:
    # 可编译性 fail-closed：parse -> desugar -> lower -> asm 全链过一遍（不落产物）。
    b_chk: BuildContext = cli_request()
    i: int = start
    src: str = ""
    emit_entry: bool = False
    tgt: list[str] = [pc_default_target()]
    while i < len(args):
        a: str = args[i]
        if a == "--diagnostics=json":
            b_chk.json_errors = True
            i += 1
            continue
        if a == "--emit-entry":
            emit_entry = True
            i += 1
            continue
        tstep: int = cli_target_opt(args, i, tgt)
        if tstep != 0:
            if tstep < 0:
                return 2
            i += tstep
            continue
        if cli_opt_level(b_chk, a):
            i += 1
            continue
        if a in ("-O1", "-Os", "-Ofast"):
            return cli_bad_opt_level(a)
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        if src != "":
            cli_err("check: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("check: missing input file" + CLI_NL + "usage: pyadamas check [-O0|-O2|-O3] <src.py>")
        return 2
    td: str = cli_tmp_dir("check")
    b_chk.target = tgt[0]
    mo: tuple[list[str], int] = cli_compile_chain(src, td + "/prog.s", b_chk)
    # 只返回成功解析全部依赖、完成标签 ABI 重试后的入口，不另行编译。
    rc: int = mo[1]
    if rc == 0 and emit_entry:
        rc = cli_emit_to_stdout(td + "/prog.s")
    cli_tmp_clean(td)
    return rc


# ── deps --json ────────────────────────────────────────────────────────

def cli_json_esc(s: str) -> str:
    out: str = ""
    i: int = 0
    while i < len(s):
        c: str = s[i]
        o: int = ord(c)
        if c == chr(34):
            out = out + "\\" + chr(34)
        elif c == "\\":
            out = out + "\\\\"
        elif o < 32:
            out = out + "\\u" + "00" + cli_hex2(o)
        else:
            out = out + c
        i += 1
    return out


def cli_hex2(v: int) -> str:
    hx: str = "0123456789abcdef"
    return hx[(v >> 4) & 15] + hx[v & 15]


def cli_deps_json(path: str) -> str:
    # 与 cpp-final:src/ir/deps_json.cpp module_graph_json 同 schema 的确定性 JSON（发布脚本只取
    # compiler.version；modules 面按「入口单模块」输出，模块图主体留给 stage0）。
    ver: str = cli_compiler_version()
    entry_path: str = path
    source: str = "project"
    if entry_path == "":
        entry_path = ""
    out: str = "{" + CLI_NL
    out = out + "  \"format\": 1," + CLI_NL
    out = out + "  \"kind\": \"pyadamas-deps\"," + CLI_NL
    part: str = "  \"compiler\": {\"version\": \"" + cli_json_esc(ver) + "\", "
    part = part + "\"module_format\": 21, \"module_abi\": 2, \"module_version\": \"0\", "
    part = part + "\"target\": \"" + pc_default_target() + "\"},"
    out = out + part + CLI_NL
    out = out + "  \"root\": \".\"," + CLI_NL
    out = out + "  \"entry\": \"__main__\"," + CLI_NL
    out = out + "  \"order\": [\"__main__\"]," + CLI_NL
    out = out + "  \"modules\": [" + CLI_NL
    part = "    {\"name\": \"__main__\", \"path\": \"" + cli_json_esc(entry_path) + "\", "
    part = part + "\"source\": \"" + source + "\", \"version\": \"0\", "
    part = part + "\"mangled\": \"__main__\", \"interface_hash\": null, "
    part = part + "\"entry\": true, \"deps\": []}"
    out = out + part + CLI_NL
    out = out + "  ]" + CLI_NL
    out = out + "}" + CLI_NL
    return out


def cli_cmd_deps(args: list[str], start: int) -> int:
    i: int = start
    out: str = ""
    path: str = ""
    while i < len(args):
        a: str = args[i]
        if a == "--json":
            i += 1
            continue
        if a in ("-o", "--out"):
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        if len(a) > 1 and a.startswith("-"):
            return cli_unknown_opt(a)
        if path != "":
            cli_err("deps: unexpected argument '" + a + "'")
            return 2
        path = a
        i += 1
    if path != "" and not os.path.exists(path):
        sys.stderr.write(path + ": error: cannot open file" + CLI_NL)
        return 1
    txt: str = cli_deps_json(path)
    if out == "":
        sys.stdout.write(txt)
        return 0
    f = open(out, "w")
    f.write(txt)
    f.close()
    return 0


# ── 顶层分派 ───────────────────────────────────────────────────────────

# Keep a pristine driver alive. Each request forks before setting flags or
# loading any module: even a rejected build cannot poison the next request.
def cli_batch_one(fields: list[str]) -> int:
    if len(fields) != 3 or fields[0] not in ["-O0", "-O2", "-O3"]:
        return 2
    if fields[1] == "" or fields[2] == "" or fields[1].startswith("-"):
        return 2
    for value in fields:
        if value.find(chr(0)) >= 0:
            return 2
    if os.name == "nt":
        return cli_batch_one_win(fields)
    pid: int = pa_jobs.spawn()
    if pid < 0:
        cli_err("cannot fork build worker")
        return 1
    if pid == 0:
        # Only the supervisor owns the input stream and status channel.
        pa_jobs.release(0)
        if pa_jobs.redirect(2, 1) < 0:
            pa_jobs.finish(1)
            return 1
        request: list[str] = [sys.argv[0], "build", fields[0], "-o", fields[2], fields[1]]
        rc: int = cli_main(request)
        sys.stderr.flush()
        pa_jobs.finish(rc)
        return rc
    status: list[int] = [0]
    if pa_jobs.reap(pid, status, 0) != pid:
        cli_err("cannot reap build worker")
        return 1
    return cli_sys_rc(status[0])


def cli_build_batch() -> int:
    if cli_env("PYADAMAS_GC_THREAD") != "" or cli_env("PYADAMAS_VT_M") != "":
        cli_err("build-batch requires a single-threaded compiler")
        return 2
    failed: int = 0
    while True:
        line: str = sys.stdin.readline()
        if line == "":
            break
        if line.endswith(CLI_NL):
            line = line[:len(line) - 1]
        if line.endswith(chr(13)):
            line = line[:len(line) - 1]
        rc: int = cli_batch_one(line.split(chr(9)))
        if rc != 0:
            failed = 1
        sys.stdout.write(str(rc) + CLI_NL)
        sys.stdout.flush()
    return failed


def cli_main(args: list[str]) -> int:
    # 返回 >=0：本函数已处理（main 直接返回该 rc）；返回 -1：不是 CLI 子命令，
    # 让位给 legacy pa_compiler 路径（<src> <out> [--mode=...] / batch / 探针模式）。
    if len(args) < 2:
        return cli_usage()
    cmd: str = args[1]
    match cmd:
        case "build-batch":
            if len(args) != 2:
                return cli_usage()
            return cli_build_batch()
        case "--help" | "-h":
            cli_write_lines(cli_help_lines())
            return 0
        case "--version" | "-V":
            sys.stdout.write("pyadamas " + cli_compiler_version() + CLI_NL)
            return 0
        case "build":
            return cli_cmd_build(args, 2)
        case "run":
            return cli_cmd_run(args, 2)
        case "asm":
            return cli_cmd_asm(args, 2)
        case "check":
            return cli_cmd_check(args, 2)
        case "deps":
            return cli_cmd_deps(args, 2)
        case _:
            # 源路径、batch 和内部探针由旧入口处理，未知选项则必须报错。
            if cmd.startswith("-"):
                return cli_unknown_opt(cmd)
            return -1

# fork only from the single-threaded, canonical compiler. The workers
# inherit one read-only IR snapshot; no reparse, additional modules or links.
def pc_requested_workers(ctx: ModuleContext, has_callback: int) -> int:
    if cli_env("PYADAMAS_PGO_TRAIN") != "" or cli_env("PYADAMAS_PGO_PROFILE") != "":
        return 1
    requested: str = cli_env("PYADAMAS_CODEGEN_JOBS")
    if os.name == "nt" or requested == "" or requested == "1":
        return 1
    if requested not in ["2", "3", "4", "5", "6", "7", "8"]:
        raise ValueError("PYADAMAS_CODEGEN_JOBS must be 1..8")
    if ctx.build.passes != "" or ctx.build.opt2 != 0 or ctx.identity.entry == 0:
        return 1
    if cli_env("PYADAMAS_GC_THREAD") != "" or cli_env("PYADAMAS_VT_M") != "":
        return 1
    if has_callback == 1:
        return 1
    if not os.path.isdir("/proc/self/fd"):
        return 1
    return int(requested)

def pc_worker_count(ctx: ModuleContext, m: Module, facts: LoweringFacts) -> int:
    requested: int = pc_requested_workers(ctx, facts.has_callback)
    if len(m.gen_meta) > 0 or len(m.imports) > 0 or len(m.funcs) < requested:
        return 1
    return requested

def pc_span_bounds(m: Module, n: int) -> list[int]:
    # Split on whole functions by IR instruction count, never by source lines.
    weights: list[int] = []
    total: int = 0
    for fn in m.funcs:
        weight: int = 8
        if len(m.span_weights) > 0:
            weight = m.span_weights[fn.idx]
        else:
            for block in fn.blocks:
                weight += len(block.insts)
        weights.append(weight)
        total += weight
    cuts: list[int] = [0]
    pos: int = 0
    consumed: int = 0
    while len(cuts) < n:
        target: int = total * len(cuts) // n
        limit: int = len(weights) - n + len(cuts)
        while pos < limit and (pos == cuts[len(cuts) - 1] or consumed < target):
            consumed += weights[pos]
            pos += 1
        cuts.append(pos)
    cuts.append(len(weights))
    return cuts

def pc_adjust_labels(text: str, base: list[int]) -> str:
    # Decode only marked numeric fields. No regexp over labels, literals or
    # comments; assembled function names, IDs and block numbers stay global.
    if text.find(chr(1)) < 0:
        return text
    fields: list[str] = text.split(chr(1))
    i: int = 1
    while i < len(fields):
        field: str = fields[i]
        sep: int = field.find(chr(2))
        if sep < 1:
            raise ValueError("invalid assembly relocation")
        packed: int = int(field[:sep])
        fields[i] = str(base[packed % 3] + packed // 3) + field[sep + 1:]
        i += 1
    return "".join(fields)

def pc_span_path(fd: int) -> str:
    return "/proc/self/fd/" + str(fd)

def pc_span_save(fd: int, text: str) -> None:
    data: bytes = text.encode()
    if len(data) > 0 and pa_jobs.send(fd, data, len(data)) != len(data):
        pa_jobs.finish(5)

def pc_span_worker(m: Module, st: EmitState, lo: int, hi: int, before: int, after: int, files: list[int], at: int, lowered: IrMod) -> int:
    base: list[int] = [st.lc[0], st.dbgseq[0], 0, 0]
    local: EmitState = new_state_for_plan(0, m.plan)
    local.unknown_index_on = st.unknown_index_on
    if before >= 0:
        local.relocate = 1
    else:
        local.lc[0] = base[0]
        local.dbgseq[0] = base[1]
    i: int = lo
    while i < hi:
        if len(m.span_weights) > 0 and len(m.funcs[i].blocks) == 0:
            m.funcs[i].blocks = irf_materialize(lowered, i)
        if len(m.cls_names) > 0:
            analyze_func(m, m.funcs[i])
        i += 1
    chunks: list[str] = emit_body_span(local, m, lo, hi)
    if len(local.cb_sigs) > 0:
        return 2
    if len(local.out) > 0:
        chunks.append(CLI_NL.join(local.out))
        local.out.clear()
    # One short message per span carries the prefix sum. All expensive
    # analysis/emission happens before this wait. A failed peer closes its pipe.
    # Class methods can require the live-object index even when signatures
    # alone do not. OR the original predicates over all decoded spans.
    needs_index: int = 0
    if module_has_unknown_vreg(m) != 0 or module_has_big(m) != 0:
        needs_index = 1
    next_base: list[int] = [local.lc[0], local.dbgseq[0], len(local.eh_plan_func), needs_index]
    if before >= 0:
        if pa_jobs.receive(before, base, 32) != 32:
            return 3
        pa_jobs.release(before)
        next_base[0] += base[0]
        next_base[1] += base[1]
        next_base[2] += base[2]
        next_base[3] = needs_index | base[3]
    if pa_jobs.send(after, next_base, 32) != 32:
        return 4
    pa_jobs.release(after)
    # The prefix is now known, so debug and LSDA records can be fixed up
    # in parallel with other spans, before transferring to the parent.
    emit_debug_span(local, lo, hi)
    pc_span_save(files[at+1], pc_adjust_labels(CLI_NL.join(local.out), base))
    local.out.clear()
    emit_eh_rows(local)
    pc_span_save(files[at+2], pc_adjust_labels(CLI_NL.join(local.out), base))
    for part in chunks:
        pc_span_save(files[at], pc_adjust_labels(part, base) + CLI_NL)
    return 0

def pc_parallel_module(m: Module, count: int, lowered: IrMod) -> str:
    tags_on(m)
    st: EmitState = new_state_for_plan(0, m.plan)
    emit_module_head(st, m)
    cuts: list[int] = pc_span_bounds(m, count)
    files: list[int] = []
    children: list[int] = []
    prev_fd: int = -1
    totals: list[int] = [0, 0, 0, 0]
    ok: bool = True
    i: int = 0
    while i < count * 3:
        fd: int = pa_jobs.scratch("pyadamas-codegen", 1)
        if fd < 0:
            ok = False
            break
        files.append(fd)
        i += 1
    i = 0
    while ok and i < count:
        # Linux x86-64: pipe writes two native 32-bit ints into one i64.
        pair: list[int] = [0]
        if pa_jobs.channel(pair) != 0:
            ok = False
            break
        rd: int = pair[0] & 4294967295
        wr: int = pair[0] >> 32
        pid: int = pa_jobs.spawn()
        if pid == 0:
            pa_jobs.release(rd)
            rc: int = pc_span_worker(m, st, cuts[i], cuts[i+1], prev_fd, wr, files, 3*i, lowered)
            pa_jobs.finish(rc)
            return ""
        pa_jobs.release(wr)
        if prev_fd >= 0:
            pa_jobs.release(prev_fd)
        prev_fd = rd
        if pid < 0:
            ok = False
            break
        children.append(pid)
        i += 1
    if prev_fd >= 0:
        if ok and pa_jobs.receive(prev_fd, totals, 32) != 32:
            ok = False
        pa_jobs.release(prev_fd)
    for child in children:
        status: list[int] = [0]
        if pa_jobs.reap(child, status, 0) != child or status[0] != 0:
            ok = False
    chunks: list[str] = []
    rows: list[str] = []
    if ok:
        chunks.append(CLI_NL.join(st.out))
        st.out.clear()
        i = 0
        while i < count:
            text: str = read_ir_text(pc_span_path(files[3*i]))
            table: str = read_ir_text(pc_span_path(files[3*i+1]))
            eh: str = read_ir_text(pc_span_path(files[3*i+2]))
            if len(text) == 0 or text[len(text)-1] != CLI_NL or len(table) == 0:
                ok = False
                break
            chunks.append(text[:len(text)-1])
            rows.append(table)
            if eh:
                st.parallel_eh.append(eh)
            i += 1
    for handle in files:
        pa_jobs.release(handle)
    if not ok:
        cli_err("parallel code generation failed")
        sys.exit(1)
    st.lc[0] = totals[0]
    st.dbgseq[0] = totals[1]
    st.span_needs_index = totals[3]
    emit_module_tail(st, m, rows, totals[1])
    chunks.append(CLI_NL.join(st.out))
    if cli_env("PYADAMAS_CODEGEN_TRACE") == "1":
        sys.stderr.write(f"parallel codegen: {count} workers, {len(m.funcs)} functions, weighted={len(m.span_weights)}" + CLI_NL)
    return CLI_NL.join(chunks) + CLI_NL

def pc_generate_module(m: Module, jobs: int, lowered: IrMod) -> str:
    if jobs > 1:
        # A classless module must know the full vreg type table before
        # deciding whether its entry can disable the unknown index.
        if len(m.cls_names) == 0:
            for af in m.funcs:
                analyze_func(m, af)
        return pc_parallel_module(m, jobs, lowered)
    for fn in m.funcs:
        analyze_func(m, fn)
    return CLI_NL.join(emit_module(m)) + CLI_NL

def pc_lower_worker(m: IrMod, env: Env, f0: IrFn, body: list[Node], batch: list[int], fd: int) -> int:
    m.packets = [""] * m.fn_scan_count
    for idx in batch:
        m.lower_lanes[idx] = 2
    gen_stmts(m, f0, env, body)
    for fi in batch:
        if m.packets[m.fn_expected[fi-1]] == "":
            return 2
    i: int = 1
    while i < len(m.packets):
        if m.packets[i] != "":
            pc_span_save(fd, str(i) + chr(2) + m.packets[i] + chr(1))
        i += 1
    return 0

def pc_lower_dispatch(m: IrMod, env: Env, f0: IrFn, body: list[Node], jobs: int) -> None:
    if jobs < 2 or len(m.fn_names) < 64 or len(m.fn_names) != len(m.fn_info):
        return
    lanes: list[list[int]] = []
    weights: list[int] = [0] * jobs
    while len(lanes) < jobs:
        lanes.append([])
    for n in body:
        if n.kind == "FUNCDEF":
            fi: int = fn_find(m, head_args(n.head))
            if fi < 1 or m.fn_info[fi-1].line != n.line or m.fn_async[fi-1] != 0:
                return
            if fi < len(m.fn_info) and m.fn_info[fi].parent == fi:
                continue
            if ft_has_lru_decorator(m.imports, n) != 0 or cm_func_has(m, fi) != 0:
                return
            target: int = 0
            j: int = 1
            while j < jobs:
                if weights[j] < weights[target]:
                    target = j
                j += 1
            size: int = 8 + len(grp(n, "body:"))
            if fi < len(m.fn_info) and m.fn_info[fi].line > n.line:
                size += m.fn_info[fi].line - n.line
            weights[target] += size
            lanes[target].append(fi)
    for lane in lanes:
        if len(lane) == 0:
            return
    children: list[int] = []
    files: list[int] = []
    m.lower_lanes = [0] * (len(m.fn_names) + 1)
    for group in lanes:
        for idx in group:
            m.lower_lanes[idx] = 1
    for batch in lanes:
        fd: int = pa_jobs.scratch("pyadamas-lower", 1)
        if fd < 0:
            break
        files.append(fd)
        pid: int = pa_jobs.spawn()
        if pid == 0:
            m.lower_rank = len(children)
            m.lower_count = jobs
            rc: int = 2
            try:
                rc = pc_lower_worker(m, env, f0, body, batch, fd)
            except ValueError:
                rc = 2
            pa_jobs.finish(rc)
            return
        if pid < 0:
            break
        children.append(pid)
    ok: bool = True
    if len(children) != jobs:
        ok = False
    for child in children:
        status: list[int] = [0]
        if pa_jobs.reap(child, status, 0) != child or status[0] != 0:
            ok = False
            if cli_env("PYADAMAS_CODEGEN_TRACE") == "1":
                sys.stderr.write(f"lower fallback status={status[0]}" + CLI_NL)
    if ok:
        # Reject incomplete, duplicated or out-of-range results before
        # publishing any body. Failed speculation reruns in source order.
        m.packets = [""] * m.fn_scan_count
        for handle in files:
            payload: str = read_ir_text(pc_span_path(handle))
            if len(payload) == 0 or payload[len(payload)-1] != chr(1):
                ok = False
                break
            for packet in payload.split(chr(1)):
                if packet != "":
                    split: int = packet.find(chr(2))
                    if split < 1 or split + 1 >= len(packet):
                        ok = False
                        break
                    key: int = int(packet[:split])
                    if key <= 0 or key >= len(m.packets) or m.packets[key] != "":
                        ok = False
                        break
                    m.packets[key] = packet[split+1:]
        for batch2 in lanes:
            for fn_i in batch2:
                if m.packets[m.fn_expected[fn_i-1]] == "":
                    ok = False
        if not ok:
            m.packets.clear()
    m.lower_lanes.clear()
    for handle2 in files:
        pa_jobs.release(handle2)

def pc_lower_module(mod: Node, srcpath: str, src: str, ctx: ModuleContext) -> IrMod:
    ctx.policy.fail_line = 0
    try:
        (m, env, f0) = lower_prepare_module(mod, srcpath, ctx.build.tags, ctx.build.links,
                                           ctx.identity, ctx.build.lower, ctx.policy)
    except ValueError:
        fl: int = ctx.policy.fail_line
        if ctx.build.json_errors and fl > 0:
            ctx.diagnostic.span(fl, 1, fl + 1, 1)
        raise
    pc_select_transfer(ctx, m.facts)
    verify: bool = ctx.build.verify_ir
    if ctx.transfer == PC_LOWERED and ctx.build.emit_ir == 0 and not verify and not ctx.dump_dir:
        m.lazy_bodies = 1
    jobs: int = 1
    if ctx.build.parallel_lower and ctx.transfer == PC_LOWERED and m.options.level == 0:
        jobs = pc_requested_workers(ctx, m.facts.has_callback)
    if jobs > 1 and src.find(chr(1)) < 0 and src.find(chr(2)) < 0 and src.find(chr(3)) < 0 and src.find(chr(4)) < 0 and src.find(chr(5)) < 0:
        pc_lower_dispatch(m, env, f0, mod.kids, jobs)
    try:
        lower_finish_module(m, env, f0, mod.kids)
    except ValueError:
        if ctx.build.json_errors and m.cur_line > 0:
            ctx.diagnostic.span(m.cur_line, 1, m.cur_line + 1, 1)
        raise
    if verify and ctx.build.passes == "":
        ctx.diagnostic.enter("verify", "E3001", "Inspect the lowered IR and the reported block.")
        snapshot: IRModule = irf_opt_input(m)
        ir_apply_opt_meta(snapshot, m.facts, m.str_bytes)
        verify_stage_ir(snapshot, "after lowering", cli_env("PYADAMAS_VERIFY_IR") == "2")
    if m.lowered > 0 and cli_env("PYADAMAS_CODEGEN_TRACE") == "1":
        sys.stderr.write(f"parallel lower: {jobs} workers, {m.lowered} functions" + CLI_NL)
    return m
