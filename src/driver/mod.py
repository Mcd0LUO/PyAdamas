# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_mod.py ——新增段：自举编译器的模块编译链（纯 Python stdlib/用户模块）。
# 顺序契约：pc_base.py → pc_irfast.py → pc_cli.py → pc_mod.py → pc_native.py → pa_compiler.py → pc_tail.py
# （与 pc_cli.py 同属 CLI 驱动层；函数体对 compile_canonical/cli_assemble 的调用在运行时解析，
#  模块加载期无前向依赖；class Native 的类体跨 pc_native→pa_compiler，本段不得插在两者之间）。
# 注意：本文件不是独立可编译单元；必须按顺序拼接后由仓库种子/上一代编译器编译（见 git show selfhost-r89:selfhost/README.md §1）。
# ── R43-SPLIT-HEADER 结束 ──
#
# 模块编译链（docs/arch/171-r73-selfhost-modules.md）：CLI 只发单文件 .s，含纯 Python
# stdlib 模块 import 的程序（97/98 例链接失败 = 缺 pyadamas$<mod>$v$0$ 模块符号）
# 只能 fail-closed 回退 C++ stage0。本段补等价子集（C++ 驱动 cpp-final:src/driver/build.cpp
# visit_unit + build_unit + link_program 的同构实现）：
#   1) 入口 .s 扫模块符号 -> 模块名（mangle 逆解码）；
#   2) 逐模块：解析源码（stdlib 表 / 用户文件）-> 模块模式 canonical 发射 .s
#      （__pa_init + pyadamas$<enc>$v$0$ 前缀符号，见 asm_mod/lower_modmode）->
#      as 成 .o（内容哈希缓存）；递归模块自己的 import；
#   3) 链接时把入口 .o 与全部模块 .o 一起交给 cc。
# fail-closed：找不到源码 / 前端拒绝模块 / 链过大 -> rc=3（回退 stage0 的显式信号）；
# 汇编等过程失败 -> rc=1。绝不静默链出半成品。

# 模块表 = cpp-final:src/driver/modules.cpp kModuleTable 里「登记了源文件」的条目（同一事实
# 来源；tools/selfhost_module_e2e.py 的 --check-table 会核对本表与 C++ 表一致）。
# 格式："<模块名>|<相对 stdlib/ 的源路径>"。
CLI_MOD_TABLE: list[str] = [
    "itertools|itertools.py",
    "io|io.py",
    "functools|functools.py",
    "__future__|__future__.py",
    "abc|abc.py",
    "argparse|argparse.py",
    "base64|base64.py",
    "binascii|binascii.py",
    "bisect|bisect.py",
    "collections.abc|collections/abc.py",
    "codecs|codecs.py",
    "calendar|calendar.py",
    "configparser|configparser.py",
    "difflib|difflib.py",
    "contextlib|contextlib.py",
    "csv|csv.py",
    "copy|copy.py",
    "dataclasses|dataclasses.py",
    "decimal|decimal.py",
    "fnmatch|fnmatch.py",
    "enum|enum.py",
    "errno|errno.py",
    "fractions|fractions.py",
    "glob|glob.py",
    "gzip|gzip.py",
    "_gzipio|_gzipio.py",
    "getpass|getpass.py",
    "hashlib|hashlib.py",
    "heapq|heapq.py",
    "hmac|hmac.py",
    "linalg|linalg.py",
    "logging|logging.py",
    "queue|queue.py",
    "shutil|shutil.py",
    "platform|platform.py",
    "pprint|pprint.py",
    "secrets|secrets.py",
    "shlex|shlex.py",
    "stat|stat.py",
    "statistics|statistics.py",
    "struct|struct.py",
    "string|string.py",
    "tarfile|tarfile.py",
    "tempfile|tempfile.py",
    "textwrap|textwrap.py",
    "traceback|traceback.py",
    "typing|typing.py",
    "urllib|urllib/__init__.py",
    "urllib.error|urllib/error.py",
    "urllib.parse|urllib/parse.py",
    "urllib.request|urllib/request.py",
    "weakref|weakref.py",
    "threading|threading.py",
    "uuid|uuid.py",
    "zipfile|zipfile.py",
    "zlib|zlib.py",
]
# 模块数上限（循环导入/符号误判的保险丝；正常程序远低于此）。
CLI_MOD_MAX: int = 256


def cli_mod_src_path(name: str) -> str:
    # 表查询：name -> 相对 stdlib/ 的源路径（未登记返回 ""）。线性扫描可接受
    # （<= 56 条；一次编译只有几十次查询）。
    i: int = 0
    while i < len(CLI_MOD_TABLE):
        row: str = CLI_MOD_TABLE[i]
        p: int = row.find("|")
        if row[0:p] == name:
            return row[p + 1:len(row)]
        i += 1
    return ""


def cli_mod_stdlib_dir() -> str:
    # 随编译器分发的 stdlib/ 源码目录。搜索序：$PYADAMAS_STDLIB_DIR -> 编译器
    # 二进制同级/上若干级（build/<b>/seed 与安装布局 bin/ 两种）-> cwd/stdlib。
    v: str = cli_env("PYADAMAS_STDLIB_DIR")
    if v == "":
        v = cli_env("PYADAMAS_STDLIB")
    if v != "" and os.path.isdir(v):
        return v
    ed: str = cli_exe_dir()
    dirs: list[str] = [ed + "/stdlib", ed + "/../stdlib", ed + "/../../stdlib",
                       ed + "/../../../stdlib", ed + "/../../../../stdlib",
                       ed + "/../lib/pyadamas/stdlib", os.getcwd() + "/stdlib"]
    i: int = 0
    while i < len(dirs):
        if os.path.isdir(dirs[i]):
            return dirs[i]
        i += 1
    return ""


def cli_mod_resolve(importer_dir: str, name: str, stdlib: str) -> str:
    # 与 lower 的 pymod_local_source 同口径：从导入方目录逐级向上找
    # <root>/a/b.py 或 <root>/a/b/__init__.py，再查本次选定的标准库。
    parts: list[str] = name.split(".")
    relname: str = ""
    i: int = 0
    while i < len(parts):
        if parts[i] == "":
            return ""
        if i > 0:
            relname += "/"
        relname += parts[i]
        i += 1
    d: str = importer_dir
    hop: int = 0
    while hop < 10:
        pref: str = ""
        if d != "":
            pref = d + "/"
        f: str = pref + relname + ".py"
        if os.path.isfile(f):
            return os.path.realpath(f)
        pk: str = pref + relname + "/__init__.py"
        if os.path.isfile(pk):
            return os.path.realpath(pk)
        if d == "":
            break
        nd: str = os.path.dirname(d)
        if nd == d:
            break
        d = nd
        hop += 1
    rel: str = cli_mod_src_path(name)
    if rel != "" and stdlib != "":
        p2: str = stdlib + "/" + rel
        if os.path.isfile(p2):
            return os.path.realpath(p2)
    return ""


def cli_hexval(c: str) -> int:
    if c >= "0" and c <= "9":
        return ord(c) - 48
    if c >= "a" and c <= "f":
        return ord(c) - 87
    return 0


def cli_hex64(v: int) -> str:
    hx: str = "0123456789abcdef"
    out: str = ""
    i: int = 15
    while i >= 0:
        out = out + hx[(v >> (4 * i)) & 15]
        i -= 1
    return out


def cli_fnv_text(t: str) -> int:
    # 内容哈希（cpp-final:src/ir/module_symbols.cpp fnv1a64 同口径；缓存键用）。
    h: int = 1469598103934665603
    data: list[int] = u_utf8(t)
    i: int = 0
    while i < len(data):
        h = u_mul64(h ^ data[i], 1099511628211)
        i += 1
    return h


def cli_compiler_stamp() -> str:
    # 编译器身份（缓存键的一部分）：大小 + mtime + 版本。本地开发/CI 下换编译器
    # mtime 必变，模块 .o 随之失效（C++ 侧用内容摘要；自举前端用廉价 stat）。
    p: str = cli_exe_path()
    sz: int = 0
    mt: int = 0
    if os.path.isfile(p):
        sz = os.path.getsize(p)
        mt = int(os.path.getmtime(p))
    return str(sz) + ":" + str(mt) + ":" + cli_compiler_version()


def cli_mod_decode(enc: str) -> str:
    # cpp-final:src/ir/module_symbols.cpp mangle_component 的逆（符号前缀 -> 模块名）。
    out: str = ""
    i: int = 0
    while i < len(enc):
        c: str = enc[i]
        if c != "_" or i + 1 >= len(enc):
            out = out + c
            i += 1
            continue
        d: str = enc[i + 1]
        if d == "1":
            out = out + "_"
            i += 2
        elif d == "2":
            out = out + "."
            i += 2
        elif d == "3":
            out = out + "-"
            i += 2
        elif d == "5":
            out = out + "@"
            i += 2
        elif d == "4" and i + 3 < len(enc):
            out = out + chr(cli_hexval(enc[i + 2]) * 16 + cli_hexval(enc[i + 3]))
            i += 4
        else:
            out = out + c
            i += 1
    return out


def cli_mod_refs(txt: str, self_name: str) -> list[str]:
    # 从 .s 文本取模块符号前缀（pyadamas$<enc(mod)>$v$0$...）：排除入口别名
    # （__entry__ = 单文件入口符号）与本模块。返回去重后的模块名列表。
    out: list[str] = []
    # 只认 import.module 发出的真实 ready 引用；常量池中的同名字符串不是依赖。
    parts: list[str] = txt.split(chr(9) + "leaq pyadamas$")
    i: int = 1
    while i < len(parts):
        seg: str = parts[i]
        mv: int = seg.find("$v$0$ready(%rip)")
        if mv > 0 and seg[0:mv].find(chr(10)) < 0:
            nm: str = cli_mod_decode(seg[0:mv])
            if len(nm) > 0 and nm != "__entry__" and nm != self_name:
                j: int = 0
                dup: bool = False
                while j < len(out):
                    if out[j] == nm:
                        dup = True
                    j += 1
                if not dup:
                    out.append(nm)
        i += 1
    return out


def cli_modcache_dir() -> str:
    # 模块 .o 缓存根：$PYADAMAS_MODCACHE -> $PYADAMAS_CACHE_DIR/selfhost-modcache
    # -> $TMPDIR/pyadamas-sh-modcache。键含编译器指纹，换编译器即失效。
    v: str = cli_env("PYADAMAS_MODCACHE")
    if v != "":
        return v
    c: str = cli_env("PYADAMAS_CACHE_DIR")
    if c != "":
        return c + "/selfhost-modcache"
    return cli_tmp_base() + "/pyadamas-sh-modcache"


def cli_mod_deps_path(sp: str) -> str:
    return os.path.dirname(sp) + "/deps"


def cli_mod_deps_valid(sp: str) -> bool:
    # 缓存产物依赖的所有传递模块源码都要与编译时一致；否则重编该模块。
    p: str = cli_mod_deps_path(sp)
    if not os.path.isfile(p):
        return False
    f = open(p, "r")
    txt: str = f.read()
    f.close()
    if txt == "":
        return True
    lines: list[str] = txt.split(chr(10))
    i: int = 0
    while i < len(lines):
        line: str = lines[i]
        i += 1
        if line == "":
            continue
        tab: int = line.find(chr(9))
        if tab <= 0:
            return False
        want: str = line[0:tab]
        src: str = line[tab + 1:len(line)]
        if not os.path.isfile(src):
            return False
        if cli_hex64(cli_fnv_text(read_source(src))) != want:
            return False
    return True


def cli_mod_deps_write(sp: str, rows: list[str]) -> None:
    cd: str = os.path.dirname(sp)
    body: str = ""
    i: int = 0
    while i < len(rows):
        body += rows[i] + chr(10)
        i += 1
    p: str = cd + "/deps"
    if os.path.isfile(p):
        f0 = open(p, "r")
        old: str = f0.read()
        f0.close()
        if old == body:
            return
    tmp: str = cd + "/deps.tmp." + str(os.getpid())
    try:
        f = open(tmp, "w")
        f.write(body)
        f.close()
        os.rename(tmp, p)
    except OSError:
        cli_rm(tmp)


def cli_mod_deps_closure(nm: str, edges: dict[str, list[str]]) -> list[str]:
    seen: list[str] = []
    pending: list[str] = []
    d0: list[str] = edges.get(nm, [])
    i: int = 0
    while i < len(d0):
        pending.append(d0[i])
        i += 1
    qi: int = 0
    while qi < len(pending):
        d: str = pending[qi]
        qi += 1
        if d == nm or d in seen:
            continue
        seen.append(d)
        dd: list[str] = edges.get(d, [])
        i = 0
        while i < len(dd):
            if dd[i] != nm and dd[i] not in seen:
                pending.append(dd[i])
            i += 1
    return seen


def cli_mod_deps_publish(names: list[str], edges: dict[str, list[str]],
                         srcmap: dict[str, str], mod_dir: dict[str, str]) -> None:
    hashes: dict[str, str] = {}
    i: int = 0
    while i < len(names):
        nm: str = names[i]
        i += 1
        cd: str = mod_dir.get(nm, "")
        if cd == "":
            continue
        closure: list[str] = cli_mod_deps_closure(nm, edges)
        rows: list[str] = []
        j: int = 0
        while j < len(closure):
            dep: str = closure[j]
            j += 1
            src: str = srcmap.get(dep, "")
            if src == "":
                continue
            hx: str = hashes.get(src, "")
            if hx == "":
                hx = cli_hex64(cli_fnv_text(read_source(src)))
                hashes[src] = hx
            rows.append(hx + chr(9) + src)
        cli_mod_deps_write(cd + "/mod.s", rows)


def cli_compile_module(src: str, out_s: str, modname: str, build: BuildContext) -> int:
    rc: int = 0
    ctx: ModuleContext = ModuleContext(build, modname)
    try:
        rc = pc_compile_file(ctx, src, out_s, False)
    except ValueError as e:
        pc_report_failure(ctx, src, str(e))
        rc = 2
    return rc


def cli_mod_compile_lto(name: str, srcpath: str, build: BuildContext) -> tuple[str, str, int]:
    # P32：LTO 模块总是按当前源码重编（不使用普通 modcache），摘要由同次编译的优化后 IR
    # 提取；这样不存在旧缓存摘要/旧对象混用。只在本构建独占创建的 lto-* 目录内写明确
    # 登记的文件，清理时不递归遍历入口临时目录。
    d: str = lto_work_dir(build)
    if d == "":
        return ("", "", 1)
    hx: str = cli_hex64(cli_fnv_text(name))
    sp: str = d + "/mod-" + hx + ".s"
    op: str = d + "/mod-" + hx + ".o"
    lto_register_file(sp)
    lto_register_file(sp + ".ir")
    lto_register_file(op)
    rc: int = cli_compile_module(srcpath, sp, name, build)
    if rc != 0:
        cli_rm(sp)
        cli_rm(sp + ".ir")
        cli_rm(op)
        return ("", "", 2)
    rc = cli_assemble_for(sp, op, build)
    if rc != 0:
        cli_rm(sp)
        cli_rm(sp + ".ir")
        cli_rm(op)
        return ("", "", 1)
    return (op, sp, 0)


def cli_mod_compile(name: str, srcpath: str, build: BuildContext) -> tuple[str, str, int]:
    # 编译单个模块 -> (.o, .s, rc)。rc：0 ok / 2 前端拒绝 / 1 汇编失败。
    # 缓存键 = 模块名 + 编译器指纹 + 源文本内容哈希（内容摘要口径；mtime 不可信）。
    f = open(srcpath, "r")
    txt: str = f.read()
    f.close()
    if lto_build_ok(build) != 0:
        return cli_mod_compile_lto(name, srcpath, build)
    # 源路径、编译档位、lowering 选项（含 stdlib 目录）、进程级标签决策与工具链配置都是缓存输入。
    settings: str = srcpath + chr(31) + build.level + chr(31) + str(build.tags)
    settings += chr(31) + build.passes + chr(31) + str(build.opt2)
    # Dynamic receiver ABI: invalidate modules compiled before scalar unboxing.
    settings += chr(31) + "dynamic-abi:1"
    settings += chr(31) + cli_env("PYADAMAS_VERIFY_IR") + chr(31) + cli_env("PYADAMAS_SCALAR_SSA")
    settings += chr(31) + build.target
    settings += chr(31) + str(build.lower.exit_elide) + chr(31) + str(build.lower.list_suffix)
    settings += chr(31) + build.lower.stdlib
    if build.pkg_stamp != "":
        settings += chr(31) + build.pkg_stamp
    # 线程隔离按环境变量是否存在判定，不能把显式空串与缺省共用缓存。
    settings += chr(31) + str(vt_isolated())
    # linear_ra tests presence, so an explicitly empty value is not unset.
    if build.opt2 == 1:
        settings += chr(31) + str(os.getenv("PYADAMAS_NO_RA") == None) + chr(31) + cli_env("PYADAMAS_RA_CALLER")
    for opt in ["TYPE_TAGS", "LANG_GAPS", "IDX_FAST", "FWD_TEMP", "SLOT_FWD",
                "FWD_GLOBAL", "CALL_LEA", "INT_TESTFUSE", "STG_FWD", "LEN_CMP",
                "RA_SLOTALIAS", "EXIT_DEC_ELIDE", "STR_INT_INLINE", "I2S_RANGE",
                "AS", "CC", "CC_FLAGS", "CROSS_CC", "WIN64_AS", "WIN64_RT"]:
        settings += chr(31) + cli_env("PYADAMAS_" + opt)
    # 即使命中缓存也要恢复该模块的 C 链接依赖；声明内容变化必须重编。
    if txt.find("cimport") >= 0:
        try:
            settings += cabi_scan(build.lower, parse_source(txt).kids, srcpath, build.links)
        except ValueError as e:
            pc_module_failure(build, srcpath, srcpath + ": " + str(e))
            return ("", "", 2)
    key: str = cli_hex64(cli_fnv_text(name + chr(31) + cli_compiler_stamp() + chr(31) + settings + chr(31) + txt))
    cd: str = cli_modcache_dir() + "/" + mangle_component(name) + "-" + key
    sp: str = cd + "/mod.s"
    op: str = cd + "/mod.o"
    if os.path.isfile(sp) and os.path.isfile(op) and cli_mod_deps_valid(sp):
        return (op, sp, 0)
    try:
        os.makedirs(cd, True)
    except OSError:
        cli_err("cannot create module cache directory: " + cd)
        return ("", "", 1)
    if not os.path.isdir(cd):
        cli_err("cannot create module cache directory: " + cd)
        return ("", "", 1)
    # One producer per cache key. Linux locks the directory inode (O_DIRECTORY | O_CLOEXEC);
    # Windows CRT open() rejects directories, so lock a sibling .lock file via LockFileEx.
    # Kernel releases either lock on exit/crash. Unsupported filesystems fall back to temp files.
    fd: int = -1
    if os.name == "nt":
        try:
            fd = os.open(cd + "/.lock", 66, 438)
        except OSError:
            fd = -1
    else:
        fd = pa_jobs.open_directory(cd, 589824)
    if fd >= 0:
        if pa_jobs.lock_directory(fd, 2) == 0:
            if os.path.isfile(sp) and os.path.isfile(op) and cli_mod_deps_valid(sp):
                pa_jobs.release(fd)
                return (op, sp, 0)
    result: tuple[str, str, int] = cli_mod_publish(name, srcpath, cd, sp, op, build)
    if fd >= 0:
        pa_jobs.release(fd)
    return result


def cli_mod_publish(name: str, srcpath: str, cd: str, sp: str, op: str, build: BuildContext) -> tuple[str, str, int]:
    ts: str = cd + "/mod.tmp." + str(os.getpid()) + ".s"
    to: str = cd + "/mod.tmp." + str(os.getpid()) + ".o"
    rc: int = cli_compile_module(srcpath, ts, name, build)
    if rc != 0:
        cli_rm(ts)
        cli_rm(ts + ".ir")
        return ("", "", 2)
    rc = cli_assemble_for(ts, to, build)
    if rc != 0:
        cli_rm(ts)
        cli_rm(ts + ".ir")
        cli_rm(to)
        return ("", "", 1)
    cli_rm(ts + ".ir")
    # 写缓存：先 .s 后 .o（读侧要求两者都在；rename 原子，并发写同内容无害）。
    try:
        os.rename(ts, sp)
    except OSError:
        return (to, ts, 0)
    try:
        os.rename(to, op)
    except OSError:
        return (to, sp, 0)
    # 锁内先落空 deps 占位，避免并发构建在 cli_mod_deps_publish 写真实依赖前
    # 因 deps 缺失把刚发布的同一模块重复编译；后续会覆盖为真实依赖清单。
    cli_mod_deps_write(sp, [])
    return (op, sp, 0)


def cli_mod_cycle_walk(nm: str, edges: dict[str, list[str]], state: dict[str, int],
                       stack: list[str], out: list[str]) -> int:
    # 模块依赖 DFS（state: 1=栈上 2=已完成）；发现回边时把环路径写入 out。
    state[nm] = 1
    stack.append(nm)
    deps: list[str] = edges.get(nm, [])
    i: int = 0
    while i < len(deps):
        d: str = deps[i]
        st: int = state.get(d, 0)
        if st == 1:
            while len(out) > 0:
                out.pop()
            was: int = 0
            j: int = 0
            while j < len(stack):
                if stack[j] == d:
                    was = 1
                if was == 1:
                    out.append(stack[j])
                j += 1
            out.append(d)
            return 1
        if st == 0:
            if cli_mod_cycle_walk(d, edges, state, stack, out) == 1:
                return 1
        i += 1
    stack.pop()
    state[nm] = 2
    return 0


def cli_module_objects(entry_s: str, entry_dir: str, build: BuildContext) -> tuple[list[str], int]:
    # 入口 .s 的模块符号闭包：递归编译模块，返回链接用 .o 列表。
    # rc：0 ok / 3 模块链不支持（找不到源码、前端拒绝等 fail-closed 信号）
    #     / 1 汇编等过程失败 / 4 需统一打开标签后重编（仅限进程内部）。
    if lto_build_ok(build) != 0:
        build.lto_base = os.path.dirname(entry_s)
        build.lto_dir = ""
    f = open(entry_s, "r")
    txt: str = f.read()
    f.close()
    pend_name: list[str] = cli_mod_refs(txt, "")
    pend_dir: list[str] = []
    i: int = 0
    while i < len(pend_name):
        pend_dir.append(entry_dir)
        i += 1
    done: list[str] = []
    objs: list[str] = []
    edges: dict[str, list[str]] = {}
    srcmap: dict[str, str] = {}
    mod_dir: dict[str, str] = {}
    qi: int = 0
    while qi < len(pend_name):
        name: str = pend_name[qi]
        idir: str = pend_dir[qi]
        qi += 1
        if name in done:
            continue
        done.append(name)
        if len(done) > CLI_MOD_MAX:
            pc_module_failure(build, idir, "module chain too large (" + str(len(done)) + " modules; limit " +
                    str(CLI_MOD_MAX) + ")")
            return ([], 3)
        srcpath: str = ""
        mapped: str = build.lower.module_map.get(name, "")
        if mapped != "":
            srcpath = os.path.realpath(mapped)
        if srcpath == "":
            srcpath = cli_mod_resolve(idir, name, build.lower.stdlib)
        if srcpath == "":
            pc_module_failure(build, idir, "cannot find module source for '" + name + "'" + CLI_NL +
                    "       searched the importer directory, package roots and the stdlib" + CLI_NL +
                    "       module table; the selfhost module chain compiles registered" + CLI_NL +
                    "       stdlib .py modules and user .py files only (fall back to the C++" + CLI_NL +
                    "       stage0 driver for native/ext modules)")
            return ([], 3)
        # lower 从 stdlib 读导出签名；同名本地文件不能沿用该签名参与链接。
        rel: str = cli_mod_src_path(name)
        if rel != "" and srcpath != os.path.realpath(build.lower.stdlib + "/" + rel):
            pc_module_failure(build, srcpath, "local module shadows standard library interface: " + srcpath)
            return ([], 3)
        # rc=4 是内部重启信号：由 cli_compile_chain 统一开启标签后再编译。
        if build.tags == 0 and tt_env() < 0 and read_source(srcpath).find("isinstance") >= 0:
            return ([], 4)
        srcmap[name] = srcpath
        mo: tuple[str, str, int] = cli_mod_compile(name, srcpath, build)
        if mo[2] != 0:
            if mo[2] == 2:
                if build.json_errors:
                    return ([], 3)
                cli_err("module '" + name + "' (" + srcpath + ") rejected by the selfhost" + CLI_NL +
                        "       frontend; fall back to the C++ stage0 driver")
                return ([], 3)
            return ([], 1)
        objs.append(mo[0])
        if os.path.basename(mo[1]) == "mod.s":
            mod_dir[name] = os.path.dirname(mo[1])
        # 模块自己的 import：继续从它的 .s 取模块符号（导入方目录 = 模块所在目录）。
        fs = open(mo[1], "r")
        mtxt: str = fs.read()
        fs.close()
        deps: list[str] = cli_mod_refs(mtxt, name)
        edges[name] = deps
        ndir: str = os.path.dirname(srcpath)
        di: int = 0
        while di < len(deps):
            d: str = deps[di]
            if d not in done:
                pend_name.append(d)
                pend_dir.append(ndir)
            di += 1
    # 循环导入在运行期按 ready=1 提前返回，部分初始化模块可能被读到未初始化
    # 全局而崩溃；构建期显式拒绝并给出环路径（fail-closed）。
    state: dict[str, int] = {}
    stack: list[str] = []
    cyc: list[str] = []
    qi = 0
    while qi < len(done):
        nmc: str = done[qi]
        if state.get(nmc, 0) == 0:
            if cli_mod_cycle_walk(nmc, edges, state, stack, cyc) == 1:
                msg: str = "circular module import: "
                k: int = 0
                while k < len(cyc):
                    if k > 0:
                        msg += " -> "
                    msg += cyc[k]
                    k += 1
                pc_module_failure(build, srcmap.get(cyc[0], ""), msg)
                return ([], 3)
        qi += 1
    if lto_build_ok(build) == 0 and len(mod_dir) > 0:
        cli_mod_deps_publish(done, edges, srcmap, mod_dir)
    return (objs, 0)
