# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Link fast path helpers: WSL PATH filtering and cached ld.lld response plans.

# WSL appends Windows directories (9p /mnt/*) to PATH; gcc's collect2 scans
# every entry and a single link can take hundreds of milliseconds. Child tools
# on POSIX therefore run with those entries removed (cached per process).
CLI_TOOL_PATH: list[str] = ["", "0"]


def cli_tool_path_prefix() -> str:
    if CLI_TOOL_PATH[1] == "0":
        CLI_TOOL_PATH[1] = "1"
        raw: str = cli_env("PATH")
        out: str = ""
        for d in raw.split(":"):
            if d == "" or d.startswith("/mnt/") or d.startswith("/media/"):
                continue
            if out == "":
                out = d
            else:
                out = out + ":" + d
        if out != "" and out != raw:
            CLI_TOOL_PATH[0] = "PATH=" + cli_shq(out) + " "
    return CLI_TOOL_PATH[0]


def cli_find_lld() -> str:
    for p in ["/usr/bin/ld.lld", "/usr/local/bin/ld.lld", "/bin/ld.lld"]:
        if os.path.exists(p):
            return p
    raw: str = cli_env("PATH")
    for d in raw.split(":"):
        if d == "" or d.startswith("/mnt/") or d.startswith("/media/"):
            continue
        c: str = d + "/ld.lld"
        if os.path.exists(c):
            return c
    return ""


def cli_lld_prepare(d: str, build: BuildContext, rt: str) -> int:
    # Trace the default cc driver once (gcc -###) and split its collect2 line
    # into ld.lld response files (d/pre, d/post). Mirrors tools/link_plan.py
    # split_arguments; any unfamiliar layout falls back to the cc link path.
    cc: str = build.tools.compiler()
    layout: str = d + "/exceptions.ld"
    f = open(layout, "w")
    f.write("SECTIONS { .gcc_except_table : { *(.gcc_except_table .gcc_except_table.*) } }" + CLI_NL)
    f.write("INSERT AFTER .text;" + CLI_NL)
    f.close()
    obj: str = d + "/lldprobe.o"
    exe: str = d + "/lldprobe"
    trace: str = d + "/lld.trace." + str(os.getpid())
    cmd: str = (cli_tool_path_prefix() + cc + " -o " + cli_shq(exe) +
                " -Wl,--eh-frame-hdr -fuse-ld=lld -Wl,--threads=1 -Xlinker -T -Xlinker " + cli_shq(layout) +
                " " + cli_shq(obj) + " " + cli_shq(rt) + " -ldl -lm -lpthread -### > /dev/null 2> " + cli_shq(trace))
    if os.system(cmd) != 0:
        return 0
    if not os.path.isfile(trace):
        return 0
    tf = open(trace, "r")
    txt: str = tf.read()
    tf.close()
    cli_rm(trace)
    line: str = ""
    for ln in txt.split(CLI_NL):
        if ln.find("/collect2 ") >= 0:
            line = ln
            break
    if line == "":
        return 0
    args: list[str] = []
    for tok in line.split(" "):
        if tok == "":
            continue
        if len(tok) >= 2 and tok.startswith('"') and tok.endswith('"'):
            tok = tok[1:len(tok) - 1]
        if tok.find(" ") >= 0 or tok.find("'") >= 0 or tok.find('"') >= 0:
            return 0
        args.append(tok)
    bi: int = -1
    i: int = 0
    while i < len(args):
        if args[i] == "--build-id":
            bi = i
            break
        i += 1
    if bi < 0:
        return 0
    keep: list[str] = []
    i = bi
    while i < len(args):
        if args[i] != "-fuse-ld=lld":
            keep.append(args[i])
        i += 1
    oi: int = -1
    mi: int = -1
    n_o: int = 0
    n_obj: int = 0
    n_exe: int = 0
    has_thr: int = 0
    has_pie: int = 0
    has_eh: int = 0
    bad: int = 0
    i = 0
    while i < len(keep):
        a: str = keep[i]
        if a == "-o":
            n_o += 1
            oi = i
        elif a == obj:
            n_obj += 1
            mi = i
        elif a == exe:
            n_exe += 1
        if a == "--threads=1":
            has_thr = 1
        if a == "-pie":
            has_pie = 1
        if a == "--eh-frame-hdr":
            has_eh = 1
        if a.startswith("@") or a.startswith("-plugin"):
            bad = 1
        i += 1
    if (n_o != 1 or n_obj != 1 or n_exe != 1 or has_thr == 0 or has_pie == 0 or
            has_eh == 0 or bad != 0):
        return 0
    if oi + 1 >= len(keep) or keep[oi + 1] != exe or mi <= oi + 1:
        return 0
    pre: list[str] = []
    i = 0
    while i < oi:
        pre.append(keep[i])
        i += 1
    i = oi + 2
    while i < mi:
        pre.append(keep[i])
        i += 1
    if mi + 1 >= len(keep) or keep[mi + 1] != rt:
        return 0
    # GNU ld searches these legacy directories by default but ld.lld does not
    # (/usr/local/lib holds locally built libraries and dev symlinks here).
    for extra in ["/usr/local/lib", "/usr/local/lib/x86_64-linux-gnu", "/usr/local/lib64",
                  "/usr/lib64", "/lib64"]:
        if os.path.isdir(extra):
            pre.append("-L" + extra)
    sfx: str = "." + str(os.getpid())
    pf = open(d + "/pre" + sfx, "w")
    s_pre: str = ""
    for a in pre:
        s_pre = s_pre + a + " "
    pf.write(s_pre + CLI_NL)
    pf.close()
    qf = open(d + "/post" + sfx, "w")
    s_post: str = ""
    i = mi + 2
    while i < len(keep):
        s_post = s_post + keep[i] + " "
        i += 1
    qf.write(s_post + CLI_NL)
    qf.close()
    os.rename(d + "/pre" + sfx, d + "/pre")
    os.rename(d + "/post" + sfx, d + "/post")
    return 1


def cli_lld_plan_dir(build: BuildContext, rt: str) -> str:
    # One plan per (cc, rt) pair, shared by every process on the host.
    key: str = cli_hex64(cli_fnv_text("v2" + chr(31) + build.tools.compiler() + chr(31) + rt))
    root: str = ""
    h: str = cli_env("HOME")
    if h != "" and os.path.isdir(h):
        root = h + "/.cache/pyadamas"
    if root == "":
        root = cli_tmp_base()
    d: str = root + "/lld-plan-" + key
    if os.path.isfile(d + "/pre") and os.path.isfile(d + "/post"):
        return d
    try:
        os.makedirs(d, True)
    except OSError:
        return ""
    if cli_lld_prepare(d, build, rt) == 0:
        return ""
    return d
