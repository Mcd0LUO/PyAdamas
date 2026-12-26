# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).

def main() -> int:
    args: list[str] = sys.argv
    # Batch canonical mode (<src> <out> pairs) amortizes process startup and runtime init.
    if len(args) >= 2 and args[1] == "batch":
        if len(args) < 4:
            sys.stderr.write("usage: pa_compiler batch <src.py> <out.s> [<src.py> <out.s> ...]\n")
            return 2
        bi: int = 2
        bfail: int = 0
        bn: int = 0
        optb: OptOptions = OptOptions()
        while bi + 1 < len(args):
            brc: int = 0
            try:
                brc = compile_canonical(args[bi], args[bi + 1], False, optb)
            except ValueError as eb:
                sys.stderr.write("batch: " + args[bi] + ": " + str(eb) + chr(10))
                brc = 2
            if brc != 0:
                bfail += 1
            bn += 1
            bi += 2
        if bfail != 0:
            sys.stderr.write("batch: failures=" + str(bfail) + " of " + str(bn) + chr(10))
            return 1
        return 0
    # Dispatch CLI subcommands first; return -1 to fall through to <src> <out> mode.
    cli_rc: int = cli_main(args)
    if cli_rc >= 0:
        return cli_rc
    if len(args) < 3:
        return cli_usage()
    srcpath: str = args[1]
    outpath: str = args[2]
    stats: bool = False
    mode: str = "native"
    opt: OptOptions = OptOptions()
    i: int = 3
    while i < len(args):
        if args[i] == "--stats":
            stats = True
        elif args[i] == "--mode=native":
            mode = "native"
        elif args[i] == "--mode=canonical":
            mode = "canonical"
        elif args[i] == "--mode=auto":
            mode = "auto"
        elif args[i] == "--emit-level=o0":
            pass
        elif args[i] == "--emit-level=o2":
            sys.stderr.write("pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see historical design notes §4 B1)" + chr(10))
            return 3
        elif opt_cli_parse(args[i], opt):
            # --opt / --opt-level / --opt-report / --opt-strict parsing lives in opt_pipe.py.
            pass
        else:
            sys.stderr.write("unknown option: " + args[i] + chr(10))
            return 2
        i += 1
    try:
        return compile_dispatch(srcpath, outpath, stats, mode, opt)
    except ValueError as e:
        sys.stderr.write("pa_compiler: " + str(e) + chr(10))
        return 2


sys.exit(main())
