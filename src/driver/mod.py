# Pure-Python module compilation driver; runtime-resolved against compiler/cli.
#
# Module compilation pipeline:
#   1) Scan entry .s for mangled module symbols to discover dependencies.
#   2) Compile each module in module mode (__pa_init + pyadamas$<enc>$v$0$ symbols)
#      into content-hashed cached .o files, recursing on its imports.
#   3) Link entry .o with all module .o files.
# Fail closed with rc=3 if source is missing, rejected, or the graph exceeds limits;
# return rc=1 on assembler or tool failures.

# Registered stdlib module table: "<module>|<relative path under stdlib/>".
# Checked for parity by tools/selfhost_module_e2e.py --check-table.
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
    "http|http/__init__.py",
    "http.client|http/client.py",
    "http.server|http/server.py",
    "ipaddress|ipaddress.py",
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
    "tomllib|tomllib.py",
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
# Safety cap on compiled module count (guards against cycles or symbol mis-scans).
CLI_MOD_MAX: int = 256


def cli_mod_src_path(name: str) -> str:
    # Linear scan over the small stdlib table; returns "" if unregistered.
    i: int = 0
    while i < len(CLI_MOD_TABLE):
        row: str = CLI_MOD_TABLE[i]
        p: int = row.find("|")
        if row[0:p] == name:
            return row[p + 1:len(row)]
        i += 1
    return ""


def cli_mod_stdlib_dir() -> str:
    # Locate stdlib/ dir: $PYADAMAS_STDLIB_DIR -> relative to binary -> cwd/stdlib.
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
    # Resolve <root>/a/b.py or <root>/a/b/__init__.py walking up from importer dir, then stdlib.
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
    # FNV-1a 64-bit content hash for cache keys.
    h: int = 1469598103934665603
    data: list[int] = u_utf8(t)
    i: int = 0
    while i < len(data):
        h = u_mul64(h ^ data[i], 1099511628211)
        i += 1
    return h


def cli_compiler_stamp() -> str:
    # Include the nullable-scalar layout even for equal-size, same-second compiler rebuilds.
    p: str = cli_exe_path()
    sz: int = 0
    mt: int = 0
    if os.path.isfile(p):
        sz = os.path.getsize(p)
        mt = int(os.path.getmtime(p))
    return "boxed-optionals:" + str(sz) + ":" + str(mt) + ":" + cli_compiler_version()


def cli_mod_decode(enc: str) -> str:
    # Inverse of mangle_component (symbol prefix -> module name).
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
    # Extract unique imported module names from pyadamas$<enc(mod)>$v$0$... symbols in .s,
    # excluding __entry__ and self.
    out: list[str] = []
    # Match only real ready references emitted by import.module, not string constants.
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
    # Module cache root: $PYADAMAS_MODCACHE -> $PYADAMAS_CACHE_DIR/selfhost-modcache -> $TMPDIR/pyadamas-sh-modcache.
    v: str = cli_env("PYADAMAS_MODCACHE")
    if v != "":
        return v
    c: str = cli_env("PYADAMAS_CACHE_DIR")
    if c != "":
        return c + "/selfhost-modcache"
    return cli_tmp_base() + "/pyadamas-sh-modcache"


class ModuleCacheAttempt:
    # Owned by one closure walk. A retry starts with no pending publications.
    def __init__(self) -> None:
        self.pending: dict[str, str] = {}
        self.generation: dict[str, str] = {}
        self.hashes: dict[str, str] = {}
        self.inputs: dict[str, list[str]] = {}


def cli_mod_path(build: BuildContext, idir: str, name: str) -> str:
    mapped: str = build.lower.module_map.get(name, "")
    if mapped != "":
        return os.path.realpath(mapped)
    return cli_mod_resolve(idir, name, build.lower.stdlib)


def cli_mod_row(kind: str, importer: str, name: str, path: str, digest: str) -> str:
    return kind + chr(9) + importer + chr(9) + name + chr(9) + path + chr(9) + digest


def cli_mod_deps_valid(rows: list[str], build: BuildContext, checked: dict[str, str]) -> bool:
    # Interface lookups and object discovery have distinct search policies.
    for row in rows:
        fields: list[str] = row.split(chr(9))
        if len(fields) != 5 or row.find(chr(10)) >= 0 or row.find(chr(13)) >= 0:
            return False
        importer: str = fields[1]
        name: str = fields[2]
        path: str = fields[3]
        if fields[0] == "I":
            imports: PyImportContext = PyImportContext(importer, "")
            imports.options = build.lower
            found: str = pymod_lookup_source(imports, importer, name)
            if found == "":
                if path != "" or fields[4] != "-":
                    return False
                continue
            if os.path.realpath(found) != path:
                return False
        elif fields[0] == "D":
            if cli_mod_path(build, os.path.dirname(importer), name) != path:
                return False
        else:
            return False
        if not cli_mod_digest_valid(path, fields[4], checked):
            return False
    return True


def cli_mod_digest_valid(path: str, want: str, checked: dict[str, str]) -> bool:
    if path not in checked:
        if not os.path.isfile(path):
            return False
        checked[path] = cli_hex64(cli_fnv_text(read_source(path)))
    return checked[path] == want


def cli_mod_probe(cd: str, name: str, build: BuildContext, attempt: ModuleCacheAttempt) -> str:
    # Read the pointer exactly once. Generations are immutable, even after replacement.
    p: str = cd + "/current"
    if not os.path.isfile(p):
        return ""
    try:
        f = open(p, "r")
        body: str = f.read()
        f.close()
    except OSError:
        return ""
    rows: list[str] = body.split(chr(10))
    if len(rows) < 2:
        return ""
    count: str = rows.pop()
    if count != "complete:" + str(len(rows) - 1):
        return ""
    generation: str = rows[0]
    if generation == "":
        return ""
    for c in generation:
        if c not in "0123456789-":
            return ""
    d: str = cd + "-g" + generation
    if not os.path.isfile(d + "/mod.s") or not os.path.isfile(d + "/mod.o"):
        return ""
    deps: list[str] = rows[1:len(rows)]
    checked: dict[str, str] = {}
    if not cli_mod_deps_valid(deps, build, checked):
        return ""
    attempt.inputs[name] = deps
    return d


def cli_mod_deps_write(cd: str, generation: str, rows: list[str]) -> None:
    body: str = generation + chr(10)
    for row in rows:
        body += row + chr(10)
    body += "complete:" + str(len(rows))
    tmp: str = cd + "-g" + generation + "/manifest.tmp"
    try:
        f = open(tmp, "w")
        f.write(body)
        f.close()
        os.replace(tmp, cd + "/current")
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


def cli_mod_deps_publish(names: list[str], edges: dict[str, list[str]], srcmap: dict[str, str],
                         attempt: ModuleCacheAttempt, build: BuildContext) -> bool:
    # Validate the entire walk before exposing anything. Never re-sign a hit.
    checked: dict[str, str] = {}
    for nm in names:
        if nm not in edges or nm not in srcmap or nm not in attempt.inputs:
            return False
        if not cli_mod_digest_valid(srcmap[nm], attempt.hashes.get(nm, ""), checked):
            return False
        if not cli_mod_deps_valid(attempt.inputs[nm], build, checked):
            return False
        for dep in edges[nm]:
            if dep not in names or cli_mod_path(build, os.path.dirname(srcmap[nm]), dep) != srcmap.get(dep, ""):
                return False
    for root in names:
        if root not in attempt.pending:
            continue
        rows: list[str] = attempt.inputs[root]
        closure: list[str] = cli_mod_deps_closure(root, edges)
        closure.append(root)
        for parent in closure:
            for child in edges[parent]:
                rows.append(cli_mod_row("D", srcmap[parent], child, srcmap[child], attempt.hashes[child]))
        cli_mod_deps_write(attempt.pending[root], attempt.generation[root], rows)
    return True


def cli_compile_module(src: str, out_s: str, ctx: ModuleContext) -> int:
    rc: int = 0
    try:
        rc = pc_compile_file(ctx, src, out_s, False)
    except ValueError as e:
        pc_report_failure(ctx, src, str(e))
        rc = 2
    return rc


def cli_mod_compile_lto(name: str, srcpath: str, build: BuildContext) -> tuple[str, str, int]:
    # LTO modules always recompile outside modcache so summaries match the current IR.
    # Write only explicitly registered files inside the exclusively created lto-* directory.
    d: str = lto_work_dir(build)
    if d == "":
        return ("", "", 1)
    hx: str = cli_hex64(cli_fnv_text(name))
    sp: str = d + "/mod-" + hx + ".s"
    op: str = d + "/mod-" + hx + ".o"
    lto_register_file(sp)
    lto_register_file(sp + ".ir")
    lto_register_file(op)
    rc: int = cli_compile_module(srcpath, sp, ModuleContext(build, name))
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


def cli_mod_compile(name: str, srcpath: str, build: BuildContext, attempt: ModuleCacheAttempt) -> tuple[str, str, int]:
    if lto_build_ok(build) != 0:
        return cli_mod_compile_lto(name, srcpath, build)
    txt: str = read_source(srcpath)
    attempt.hashes[name] = cli_hex64(cli_fnv_text(txt))
    # Source path, opt level, lowering options (including stdlib dir), tag decision, and toolchain affect cache key.
    settings: str = srcpath + chr(31) + build.level + chr(31) + str(build.tags)
    settings += chr(31) + build.passes + chr(31) + str(build.opt2)
    # Dynamic receiver ABI: invalidate modules compiled before scalar unboxing.
    settings += chr(31) + "dynamic-abi:1"
    settings += chr(31) + cli_env("PYADAMAS_VERIFY_IR") + chr(31) + cli_env("PYADAMAS_SCALAR_SSA")
    settings += chr(31) + build.tools.object_key()
    settings += chr(31) + str(build.lower.exit_elide) + chr(31) + str(build.lower.list_suffix)
    settings += chr(31) + build.lower.stdlib
    if build.pkg_stamp != "":
        settings += chr(31) + build.pkg_stamp
    # Distinguish explicit empty thread-isolation env var from unset.
    settings += chr(31) + str(vt_isolated())
    # linear_ra tests presence, so an explicitly empty value is not unset.
    if build.opt2 == 1:
        settings += chr(31) + str(os.getenv("PYADAMAS_NO_RA") == None) + chr(31) + cli_env("PYADAMAS_RA_CALLER")
    for opt in ["TYPE_TAGS", "LANG_GAPS", "IDX_FAST", "FWD_TEMP", "SLOT_FWD",
                "FWD_GLOBAL", "CALL_LEA", "INT_TESTFUSE", "STG_FWD", "LEN_CMP",
                "RA_SLOTALIAS", "EXIT_DEC_ELIDE", "STR_INT_INLINE", "I2S_RANGE"]:
        settings += chr(31) + cli_env("PYADAMAS_" + opt)
    # Restore C link dependencies even on cache hit; changes in declarations must recompile.
    if txt.find("cimport") >= 0:
        try:
            settings += cabi_scan(build.lower, parse_source(txt).kids, srcpath, build.links)
        except ValueError as e:
            pc_module_failure(build, srcpath, srcpath + ": " + str(e))
            return ("", "", 2)
    key: str = cli_hex64(cli_fnv_text(name + chr(31) + cli_compiler_stamp() + chr(31) + settings + chr(31) + attempt.hashes[name]))
    cd: str = cli_modcache_dir() + "/" + mangle_component(name) + "-" + key
    hit: str = cli_mod_probe(cd, name, build, attempt)
    sp: str = hit + "/mod.s"
    op: str = hit + "/mod.o"
    if hit != "":
        return (op, sp, 0)
    try:
        os.makedirs(cd, True)
    except OSError:
        cli_err("cannot create module cache directory: " + cd)
        return ("", "", 1)
    if not os.path.isdir(cd):
        cli_err("cannot create module cache directory: " + cd)
        return ("", "", 1)
    # Serialize compilation, not closure walks (which can visit keys in opposite orders).
    # Linux locks the directory inode (O_DIRECTORY | O_CLOEXEC);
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
            hit = cli_mod_probe(cd, name, build, attempt)
            if hit != "":
                sp = hit + "/mod.s"
                op = hit + "/mod.o"
                pa_jobs.release(fd)
                return (op, sp, 0)
    result: tuple[str, str, int] = cli_mod_publish(name, srcpath, cd, txt, build, attempt)
    if fd >= 0:
        pa_jobs.release(fd)
    return result


def cli_mod_publish(name: str, srcpath: str, cd: str, txt: str, build: BuildContext,
                    attempt: ModuleCacheAttempt) -> tuple[str, str, int]:
    # Exclusive sibling directories preserve the flat */mod.o layout for cache tools.
    generation: str = ""
    d: str = ""
    i: int = 0
    while i < 1000:
        generation = str(os.getpid()) + "-" + str(i)
        d = cd + "-g" + generation
        try:
            os.makedirs(d, False)
        except OSError:
            i += 1
            continue
        break
    if i == 1000:
        cli_err("cannot allocate module cache generation: " + cd)
        return ("", "", 1)
    ts: str = d + "/mod.tmp." + str(os.getpid()) + ".s"
    to: str = d + "/mod.o"
    sp: str = d + "/mod.s"
    ctx: ModuleContext = ModuleContext(build, name)
    ctx.cache_source.append(txt)
    rc: int = cli_compile_module(srcpath, ts, ctx)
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
    try:
        os.rename(ts, sp)
    except OSError:
        return ("", "", 1)
    rows: list[str] = []
    for item in ctx.cache_inputs:
        digest: str = "-"
        if item[2] != "":
            digest = cli_hex64(cli_fnv_text(item[3]))
        row: str = cli_mod_row("I", item[0], item[1], item[2], digest)
        if row not in rows:
            rows.append(row)
    attempt.inputs[name] = rows
    attempt.pending[name] = cd
    attempt.generation[name] = generation
    return (to, sp, 0)


def cli_mod_cycle_walk(nm: str, edges: dict[str, list[str]], state: dict[str, int],
                       stack: list[str], out: list[str]) -> int:
    # Module dependency DFS (state: 1=on-stack, 2=done); writes cycle path to out on back-edge.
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
    # Compile transitive module closure of entry .s; return .o list for linking.
    # rc: 0 ok, 3 unsupported, 1 assembly/tool failure, 4 internal retry with tags enabled.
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
    attempt: ModuleCacheAttempt = ModuleCacheAttempt()
    qi: int = 0
    while qi < len(pend_name):
        name: str = pend_name[qi]
        idir: str = pend_dir[qi]
        qi += 1
        if name in done:
            if srcmap[name] != cli_mod_path(build, idir, name):
                pc_module_failure(build, idir, "conflicting module sources for " + name)
                return ([], 3)
            continue
        done.append(name)
        if len(done) > CLI_MOD_MAX:
            pc_module_failure(build, idir, "module chain too large (" + str(len(done)) + " modules; limit " +
                    str(CLI_MOD_MAX) + ")")
            return ([], 3)
        srcpath: str = cli_mod_path(build, idir, name)
        if srcpath == "":
            pc_module_failure(build, idir, "cannot find module source for '" + name + "'" + CLI_NL +
                    "       searched the importer directory, package roots and the stdlib" + CLI_NL +
                    "       module table; the selfhost module chain compiles registered" + CLI_NL +
                    "       stdlib .py modules and user .py files only (fall back to the C++" + CLI_NL +
                    "       stage0 driver for native/ext modules)")
            return ([], 3)
        # Do not reuse a stdlib export signature for a local file of the same name.
        rel: str = cli_mod_src_path(name)
        if rel != "" and srcpath != os.path.realpath(build.lower.stdlib + "/" + rel):
            pc_module_failure(build, srcpath, "local module shadows standard library interface: " + srcpath)
            return ([], 3)
        # Internal restart signal: cli_compile_chain retries with tags enabled.
        if build.tags == 0 and tt_env() < 0 and read_source(srcpath).find("isinstance") >= 0:
            return ([], 4)
        srcmap[name] = srcpath
        mo: tuple[str, str, int] = cli_mod_compile(name, srcpath, build, attempt)
        if mo[2] != 0:
            if mo[2] == 2:
                if build.json_errors:
                    return ([], 3)
                cli_err("module '" + name + "' (" + srcpath + ") rejected by the selfhost" + CLI_NL +
                        "       frontend; fall back to the C++ stage0 driver")
                return ([], 3)
            return ([], 1)
        objs.append(mo[0])
        # Recurse on the module's own imports relative to the module's directory.
        fs = open(mo[1], "r")
        mtxt: str = fs.read()
        fs.close()
        deps: list[str] = cli_mod_refs(mtxt, name)
        edges[name] = deps
        ndir: str = os.path.dirname(srcpath)
        di: int = 0
        while di < len(deps):
            d: str = deps[di]
            pend_name.append(d)
            pend_dir.append(ndir)
            di += 1
    # Reject cyclic imports at build time instead of exposing partially initialized globals.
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
    if lto_build_ok(build) == 0 and len(attempt.pending) > 0:
        if not cli_mod_deps_publish(done, edges, srcmap, attempt, build):
            pc_module_failure(build, entry_dir, "module inputs changed during compilation; retry the build")
            return ([], 3)
    return (objs, 0)
