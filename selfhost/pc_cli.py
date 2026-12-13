# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_cli.py —— R72 新增段：自举编译器的用户 CLI（build/run/asm/check/deps/--help）。
# 顺序契约：pc_base.py → pc_irfast.py → pc_cli.py → pc_native.py → pa_compiler.py → pc_tail.py
#（注意：class Native 的类体跨 pc_native.py -> pa_compiler.py 两段，本段只能插在 pc_native 之前。
#  各 harness 用显式文件列表按序 cat，禁止 glob 排序）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由 stage0 编译（见 selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
#
# R72 CLI（docs/arch/166-r72-selfhost-cli.md）：让 seed（stage0 编 L5 得到的自举二进制）
# 能当 pyadamas 前端用：
#   build [-O0] [-o out] [--asan] <src.py>    canonical 发射 .s -> as/cc 链出可执行
#   run   [-O0] [--asan] <src.py> [args...]   编译到临时目录 -> 执行 -> 透传返回码
#   asm   [-O0] [-o out.s] <src.py>           .s 写文件（缺省 stdout）
#   check <src.py>                            可编译性 fail-closed 检查（不支持 -> 非零 + stderr）
#   deps  [--json] [-o out] [<src.py>]        version/target 等确定性 JSON（发布脚本依赖）
#   --help / -h、--version / -V
# 兼容：<src.py> <out.s> [--mode=...]、batch 仍走原 pa_compiler 主路径（本段返回 -1 让位）。
#
# 关键实现约束（本文件被 stage0 编进 seed、又被 seed 编进 stage2，必须落在 pa 子集内）：
#   * as/cc 走 os.system（runtime 提供 pa_os_system；返回裸 wait status，按 WIFEXITED 解码）；
#   * rt.o 定位：$PYADAMAS_RT_O / $BOOTSTRAP_RT_O → 编译器同目录 → 上两级/lib/pyadamas → cwd；
#   * 未知选项/不支持档位一律非零退出（不静默忽略；-O1/-O2/-O3 当前 fail-closed，留给回退层）；
#   * 不改 canonical 发射路径：复用 compile_canonical(src, out, stats=False)。

import os
import sys

CLI_NL: str = chr(10)


# ── CLI 基础工具 ────────────────────────────────────────────────────────

def cli_shq(s: str) -> str:
    # shell 单引号（与 src/driver/util.cpp shell_quote 同形）。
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


def cli_bad_opt_level(a: str) -> int:
    # selfhost 前端当前只实现 canonical -O0 发射（-O1/-O2 的 -O2 管线未就绪，
    # R57 --emit-level=o2 契约 fail-closed rc=3）；这里显式拒绝而不是静默降档，
    # 让上层「seed 失败 -> 自动回退 C++ stage0」能拿到明确信号。
    cli_err("option '" + a + "' not supported by the selfhost frontend " +
            "(canonical -O0 only; retry with the C++ stage0 for -O1/-O2/-O3)")
    return 3


def cli_sys_rc(w: int) -> int:
    # os.system 的返回值 = C system() 的裸 wait status（不是退出码）。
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
                     "[--opt=fold|inline|licm|ifconv|ilv|bce|all|pipe|none] " +
                     "[--opt-level=1|2] [--opt-report] [--opt-strict] [--emit-level=o0|o2]" + CLI_NL +
                     "       pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]" + CLI_NL +
                     "       pa_compiler build [-O0] [-o out] [--asan] <src.py>" + CLI_NL +
                     "       pa_compiler run [-O0] <src.py> [args...]" + CLI_NL +
                     "       pa_compiler asm [-o out.s] <src.py> | check <src.py> | deps [--json]" + CLI_NL)
    return 2


def cli_write_lines(ls: list[str]) -> None:
    out: str = ""
    i: int = 0
    while i < len(ls):
        out = out + ls[i] + CLI_NL
        i += 1
    sys.stdout.write(out)


def cli_help_lines() -> list[str]:
    return [
        "pyadamas " + cli_compiler_version() + "（selfhost 自举前端）",
        "",
        "usage: pyadamas <command> [options] <file.py>",
        "",
        "commands:",
        "  build [-O0] [-o out] [--asan] <src.py>   编译并链接成可执行文件（缺省输出 = src 去 .py）",
        "  run   [-O0] [--asan] <src.py> [args...]  编译、链接并运行（程序参数原样透传；返回码透传）",
        "  asm   [-O0] [-o out.s] <src.py>          输出 canonical -O0 汇编（缺省 stdout）",
        "  check <src.py>                           可编译性检查：不支持的结构 -> 非零退出 + 诊断",
        "  deps  [--json] [-o out] [<src.py>]       输出确定性 JSON（compiler.version/target 等）",
        "",
        "global:",
        "  --help, -h        本帮助",
        "  --version, -V     版本号",
        "",
        "legacy（保留给既有 harness/自举链）:",
        "  <src.py> <out.s> [--stats] [--mode=native|canonical|auto] [--opt=...] ...",
        "  batch <src.py> <out.s> [<src.py> <out.s> ...]",
        "",
        "environment:",
        "  PYADAMAS_RT_O / PYADAMAS_RT_ASAN_O  运行时对象（rt.o / rt_asan.o）路径；缺省找编译器同目录",
        "  PYADAMAS_AS / PYADAMAS_CC           汇编器/链接器命令（缺省 as / cc）",
        "  PYADAMAS_CC_FLAGS                   as/cc 共用的额外 flag（与 C++ 驱动同义）",
        "  PYADAMAS_VERSION                    deps --json 的版本覆盖（缺省按 CHANGELOG.md 首条版本）",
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
    lines: list[str] = txt.split(CLI_NL)
    i: int = 0
    while i < len(lines):
        ln: str = lines[i]
        if len(ln) > 4 and ln[0:4] == "## [" :
            j: int = ln.find("]")
            if j > 4:
                return ln[4:j]
        i += 1
    return ""


# ── 临时目录 / 运行时对象 / as+cc ──────────────────────────────────────

def cli_tmp_base() -> str:
    t: str = cli_env("TMPDIR")
    if t != "":
        return t
    return "/tmp"


def cli_tmp_dir(tag: str) -> str:
    # 每进程一个临时目录（pid 唯一；重复残留只会同 pid 复用，文件逐个覆盖）。
    td: str = cli_tmp_base() + "/pyadamas-sh-" + tag + "-" + str(os.getpid())
    os.makedirs(td, True)
    return td


def cli_tmp_clean(td: str) -> None:
    cli_rm(td + "/prog.s")
    cli_rm(td + "/prog.o")
    cli_rm(td + "/prog.bin")
    cli_rmdir(td)


def cli_exe_path() -> str:
    # 自举 lower 不建模 sys.executable（pa 子集只支持 sys.argv/exit/std*），用 argv[0]；
    # 发布包把 rt.o 放在二进制同目录时 dirname(argv[0]) 即可命中。
    return sys.argv[0]


def cli_find_obj(envs: list[str], names: list[str]) -> str:
    i: int = 0
    while i < len(envs):
        v: str = cli_env(envs[i])
        if v != "" and os.path.exists(v):
            return v
        i += 1
    ed: str = os.path.dirname(cli_exe_path())
    dirs: list[str] = [ed, ed + "/..", ed + "/../lib/pyadamas", ed + "/../share/pyadamas/lib",
                       os.getcwd()]
    i = 0
    while i < len(dirs):
        j: int = 0
        while j < len(names):
            p: str = dirs[i] + "/" + names[j]
            if os.path.exists(p):
                return p
            j += 1
        i += 1
    return ""


def cli_find_rt(asan: int) -> str:
    if asan == 1:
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
    # 与 src/driver/build_unit.cpp assemble_object 同口径：无额外 flag 时直调
    # "as --64 -c"；有 PYADAMAS_CC_FLAGS（例如 -fsanitize=address）时退回 cc -c。
    flags: str = cli_cc_flags()
    if flags != "":
        cmd: str = cli_cc_cmd() + " -c -o " + cli_shq(op) + " " + cli_shq(sp) + flags
    else:
        cmd = cli_as_cmd() + " --64 -c -o " + cli_shq(op) + " " + cli_shq(sp)
    w: int = os.system(cmd)
    if w != 0:
        cli_err("assembler failed" + CLI_NL + "       command: " + cmd)
        return 1
    return 0


def cli_link(objs: list[str], out: str, rt: str, asan: int) -> int:
    # 与 src/driver/build.cpp link_program 的 cc 回退路径同口径（direct-ld 是
    # stage0 的启动开销优化；自举前端先只走 cc，产物语义不变）。
    # R73：objs = 入口 .o + 模块 .o 列表（模块编译链，见 cli_module_objects）。
    san: str = ""
    if asan == 1:
        san = " -fsanitize=address"
    ob: str = ""
    i: int = 0
    while i < len(objs):
        ob = ob + " " + cli_shq(objs[i])
        i += 1
    cmd: str = (cli_cc_cmd() + " -o " + cli_shq(out) + " -Wl,--eh-frame-hdr" + san +
                cli_cc_flags() + ob + " " + cli_shq(rt) + " -ldl -lm")
    w: int = os.system(cmd)
    if w != 0:
        cli_err("link failed" + CLI_NL + "       command: " + cmd)
        return 1
    return 0


# ── 编译入口（canonical 发射；错误口径与 C++ 版近似）───────────────────

def cli_compile_one(src: str, out_s: str) -> int:
    # 1 = 读文件失败（C++ E4005）；2 = 语言子集/语法不支持（legacy pa rc=2）。
    mod_canon_begin()  # 入口单文件口径（清掉上一个模块编译的模式残留）
    if not os.path.isfile(src):
        sys.stderr.write(src + ": error: cannot open file" + CLI_NL)
        return 1
    rc: int = 0
    try:
        rc = compile_canonical(src, out_s, False)
    except ValueError as e:
        sys.stderr.write(src + ": error: " + str(e) + CLI_NL)
        sys.stderr.write("1 error" + CLI_NL)
        return 2
    return rc


# ── build ──────────────────────────────────────────────────────────────

def cli_default_out(src: str) -> str:
    n: int = len(src)
    if n > 3 and src[n - 3:n] == ".py":
        return src[0:n - 3]
    return src


def cli_do_build(src: str, out: str, asan: int, tag: str) -> int:
    td: str = cli_tmp_dir(tag)
    rc: int = cli_compile_one(src, td + "/prog.s")
    if rc != 0:
        cli_tmp_clean(td)
        return rc
    # R73 模块编译链：入口 .s 里的 pyadamas$<mod>$v$0$ 模块符号闭包 -> 递归编译
    # 模块 .o（缓存）。返回 rc=3 = 模块链不支持（fail-closed 回退 stage0 信号）。
    objs: list[str] = []
    if cli_has_module_refs(td + "/prog.s") == 1:
        mo: tuple[list[str], int] = cli_module_objects(td + "/prog.s", os.path.dirname(src))
        if mo[1] != 0:
            cli_tmp_clean(td)
            return mo[1]
        objs = mo[0]
    rt: str = cli_find_rt(asan)
    if rt == "":
        cli_err("cannot locate runtime object (rt.o" + ("/rt_asan.o" if asan == 1 else "") + ")" + CLI_NL +
                "       searched $PYADAMAS_RT_O/$BOOTSTRAP_RT_O and the compiler directory" + CLI_NL +
                "       set PYADAMAS_RT_O (or place rt.o next to the compiler)")
        cli_tmp_clean(td)
        return 1
    rc = cli_assemble(td + "/prog.s", td + "/prog.o")
    if rc == 0:
        all_objs: list[str] = [td + "/prog.o"]
        i: int = 0
        while i < len(objs):
            all_objs.append(objs[i])
            i += 1
        rc = cli_link(all_objs, out, rt, asan)
    cli_tmp_clean(td)
    return rc


def cli_cmd_build(args: list[str], start: int) -> int:
    i: int = start
    out: str = ""
    src: str = ""
    asan: int = 0
    while i < len(args):
        a: str = args[i]
        if a == "-o" or a == "--out":
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        if a == "-O0":
            i += 1
            continue
        if a == "-O1" or a == "-O2" or a == "-O3" or a == "-Os" or a == "-Ofast":
            return cli_bad_opt_level(a)
        if a == "--asan":
            asan = 1
            i += 1
            continue
        if len(a) > 1 and a[0:1] == "-":
            return cli_unknown_opt(a)
        if src != "":
            cli_err("build: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("build: missing input file" + CLI_NL +
                "usage: pyadamas build [-O0] [-o out] [--asan] <src.py>")
        return 2
    if out == "":
        out = cli_default_out(src)
    return cli_do_build(src, out, asan, "build")


# ── run ────────────────────────────────────────────────────────────────

def cli_run_prog(binpath: str, pargs: list[str]) -> int:
    cmd: str = cli_shq(binpath)
    i: int = 0
    while i < len(pargs):
        cmd = cmd + " " + cli_shq(pargs[i])
        i += 1
    w: int = os.system(cmd)
    return cli_sys_rc(w)


def cli_cmd_run(args: list[str], start: int) -> int:
    i: int = start
    src: str = ""
    asan: int = 0
    pargs: list[str] = []
    tail: int = 0
    while i < len(args):
        a: str = args[i]
        if tail == 1:
            pargs.append(a)
            i += 1
            continue
        if a == "--":
            tail = 1
            i += 1
            continue
        if src != "":
            # 任务口径：run <src.py> [args...] —— src 之后全部是程序参数（含 - 开头的）。
            pargs.append(a)
            i += 1
            continue
        if a == "-O0":
            i += 1
            continue
        if a == "-O1" or a == "-O2" or a == "-O3" or a == "-Os" or a == "-Ofast":
            return cli_bad_opt_level(a)
        if a == "--asan":
            asan = 1
            i += 1
            continue
        if len(a) > 1 and a[0:1] == "-":
            return cli_unknown_opt(a)
        src = a
        i += 1
    if src == "":
        cli_err("run: missing input file" + CLI_NL +
                "usage: pyadamas run [-O0] [--asan] <src.py> [args...]")
        return 2
    td: str = cli_tmp_dir("run")
    rc: int = cli_compile_one(src, td + "/prog.s")
    if rc != 0:
        cli_tmp_clean(td)
        return rc
    # R73 模块编译链（与 build 同口径；rc=3 = fail-closed 回退信号）。
    objs: list[str] = []
    if cli_has_module_refs(td + "/prog.s") == 1:
        mo: tuple[list[str], int] = cli_module_objects(td + "/prog.s", os.path.dirname(src))
        if mo[1] != 0:
            cli_tmp_clean(td)
            return mo[1]
        objs = mo[0]
    rt: str = cli_find_rt(asan)
    if rt == "":
        cli_err("cannot locate runtime object (rt.o" + ("/rt_asan.o" if asan == 1 else "") + ")")
        cli_tmp_clean(td)
        return 1
    rc = cli_assemble(td + "/prog.s", td + "/prog.o")
    if rc == 0:
        all_objs: list[str] = [td + "/prog.o"]
        i: int = 0
        while i < len(objs):
            all_objs.append(objs[i])
            i += 1
        rc = cli_link(all_objs, td + "/prog.bin", rt, asan)
    if rc != 0:
        cli_tmp_clean(td)
        return rc
    rc = cli_run_prog(td + "/prog.bin", pargs)
    cli_tmp_clean(td)
    return rc


# ── asm ────────────────────────────────────────────────────────────────

def cli_emit_to_stdout(sp: str) -> int:
    f = open(sp, "r")
    txt: str = f.read()
    f.close()
    sys.stdout.write(txt)
    return 0


def cli_has_module_refs(sp: str) -> int:
    # 纯 Python stdlib 模块（ModuleKind::Python）的成员是 extern 全局符号
    # pyadamas$<mod>$v$0$...；入口模块自己的符号带别名前缀 _1_1entry_1_1（首字符 _）。
    # 自举前端目前只发射单文件 .s（模块编译链在 C++ 驱动里），build/run 遇到
    # 模块符号必须 fail-closed（rc=3）让上层回退 stage0，不能静默链出半成品。
    f = open(sp, "r")
    txt: str = f.read()
    f.close()
    parts: list[str] = txt.split("pyadamas$")
    i: int = 1
    while i < len(parts):
        seg: str = parts[i]
        if len(seg) > 0:
            c: str = seg[0:1]
            if (c >= "a" and c <= "z") or (c >= "A" and c <= "Z"):
                if seg.find("$v$0$") >= 1:
                    return 1
        i += 1
    return 0


def cli_cmd_asm(args: list[str], start: int) -> int:
    i: int = start
    out: str = ""
    src: str = ""
    while i < len(args):
        a: str = args[i]
        if a == "-o" or a == "--out":
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        if a == "-O0":
            i += 1
            continue
        if a == "-O1" or a == "-O2" or a == "-O3" or a == "-Os" or a == "-Ofast":
            return cli_bad_opt_level(a)
        if len(a) > 1 and a[0:1] == "-":
            return cli_unknown_opt(a)
        if src != "":
            cli_err("asm: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("asm: missing input file" + CLI_NL +
                "usage: pyadamas asm [-O0] [-o out.s] <src.py>")
        return 2
    if out != "":
        return cli_compile_one(src, out)
    td: str = cli_tmp_dir("asm")
    rc: int = cli_compile_one(src, td + "/prog.s")
    if rc == 0:
        rc = cli_emit_to_stdout(td + "/prog.s")
    cli_tmp_clean(td)
    return rc


# ── check ──────────────────────────────────────────────────────────────

def cli_cmd_check(args: list[str], start: int) -> int:
    # 可编译性 fail-closed：parse -> desugar -> lower -> asm 全链过一遍（不落产物）。
    i: int = start
    src: str = ""
    while i < len(args):
        a: str = args[i]
        if a == "-O0":
            i += 1
            continue
        if a == "-O1" or a == "-O2" or a == "-O3" or a == "-Os" or a == "-Ofast":
            return cli_bad_opt_level(a)
        if len(a) > 1 and a[0:1] == "-":
            return cli_unknown_opt(a)
        if src != "":
            cli_err("check: unexpected argument '" + a + "'")
            return 2
        src = a
        i += 1
    if src == "":
        cli_err("check: missing input file" + CLI_NL + "usage: pyadamas check <src.py>")
        return 2
    if not os.path.isfile(src):
        sys.stderr.write(src + ": error: cannot open file" + CLI_NL)
        return 1
    td: str = cli_tmp_dir("check")
    rc: int = 0
    try:
        rc = compile_canonical(src, td + "/prog.s", False)
    except ValueError as e:
        sys.stderr.write(src + ": error: " + str(e) + CLI_NL)
        sys.stderr.write("1 error" + CLI_NL)
        rc = 2
    # R73：模块符号闭包也过一遍（模块源码解析->发射->汇编），fail-closed 同 build。
    if rc == 0 and cli_has_module_refs(td + "/prog.s") == 1:
        mo: tuple[list[str], int] = cli_module_objects(td + "/prog.s", os.path.dirname(src))
        rc = mo[1]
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
    # 与 src/ir/deps_json.cpp module_graph_json 同 schema 的确定性 JSON（发布脚本只取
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
    part = part + "\"target\": \"x86_64-sysv\"},"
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
        if a == "-o" or a == "--out":
            if i + 1 >= len(args):
                return cli_need_value(a)
            out = args[i + 1]
            i += 2
            continue
        if len(a) > 1 and a[0:1] == "-":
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

def cli_main(args: list[str]) -> int:
    # 返回 >=0：本函数已处理（main 直接返回该 rc）；返回 -1：不是 CLI 子命令，
    # 让位给 legacy pa_compiler 路径（<src> <out> [--mode=...] / batch / 探针模式）。
    if len(args) < 2:
        return cli_usage()
    cmd: str = args[1]
    if cmd == "--help" or cmd == "-h":
        cli_write_lines(cli_help_lines())
        return 0
    if cmd == "--version" or cmd == "-V":
        sys.stdout.write("pyadamas " + cli_compiler_version() + CLI_NL)
        return 0
    if cmd == "build":
        return cli_cmd_build(args, 2)
    if cmd == "run":
        return cli_cmd_run(args, 2)
    if cmd == "asm":
        return cli_cmd_asm(args, 2)
    if cmd == "check":
        return cli_cmd_check(args, 2)
    if cmd == "deps":
        return cli_cmd_deps(args, 2)
    if cmd == "batch":
        return -1
    if cmd == "tokens" or cmd == "ast" or cmd == "check_probe" or cmd == "ir" or cmd == "canonical" or cmd == "native":
        # L5 探针/legacy 模式（selfhost_splice 的 tokens/ast/check_probe）不归 CLI 管。
        return -1
    if len(cmd) > 0 and cmd[0:1] == "-":
        return cli_unknown_opt(cmd)
    return -1
