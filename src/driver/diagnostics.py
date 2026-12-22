# ── R43-SPLIT-HEADER 开始（拼接顺序契约；tools/selfhost_split_check.py 校验时整块删除）──
# 本文件：pc_diagnostics.py —— 请求内诊断与编译阶段观察。
# 顺序契约：pc_base.py → pc_diagnostics.py → pc_irfast.py。
# 仅供驱动使用；不向前端、IR 和优化器注入全局回调。
# ── R43-SPLIT-HEADER 结束 ──

class CompileDiagnostic:
    def __init__(self) -> None:
        self.stage: str = "input"
        self.code: str = "E4005"
        self.hint: str = "Check the path and file permissions."
        self.line: int = 0
        self.column: int = 0
        self.end_line: int = 0
        self.end_column: int = 0

    def enter(self, stage: str, code: str, hint: str) -> None:
        self.stage = stage
        self.code = code
        self.hint = hint
        self.line = 0
        self.column = 0
        self.end_line = 0
        self.end_column = 0

    def span(self, line: int, column: int, last: int, end: int) -> None:
        self.line = line
        self.column = column
        self.end_line = last
        self.end_column = end

    def json_line(self, path: str, message: str) -> str:
        location: str = "null"
        if self.line > 0:
            location = ('{"line":' + str(self.line) + ',"column":' + str(self.column) +
                        ',"endLine":' + str(self.end_line) + ',"endColumn":' + str(self.end_column) + "}")
        return ('{"severity":"error","code":"' + self.code + '","stage":"' + self.stage +
                '","path":"' + cli_json_esc(path) + '","range":' + location +
                ',"message":"' + cli_json_esc(message) + '","hint":"' + cli_json_esc(self.hint) + '"}' + chr(10))


def pc_report_failure(ctx: ModuleContext, src: str, message: str) -> None:
    if ctx.build.json_errors:
        diag: CompileDiagnostic = ctx.diagnostic
        if diag.stage == "parser" and message.startswith("expected : got "):
            diag.hint = "Insert a colon after the statement header."
        elif diag.stage == "lexer" and message == "bad indentation":
            diag.hint = "Align this line with an enclosing block and use consistent indentation."
        elif diag.stage == "lower" and message.startswith("unsupported: unknown name "):
            diag.hint = "Check the spelling or define or import the name before this use."
        sys.stderr.write(ctx.diagnostic.json_line(src, message))
    else:
        sys.stderr.write(src + ": error: " + message + chr(10))


def pc_module_failure(build: BuildContext, path: str, message: str) -> None:
    if build.json_errors:
        diag: CompileDiagnostic = CompileDiagnostic()
        diag.enter("module", "E4101", "Check the import path and the module declaration.")
        sys.stderr.write(diag.json_line(path, message))
    else:
        cli_err(message)


def pc_parse_located(src: str, diag: CompileDiagnostic) -> Node:
    # Use the failing cursor itself. Literal token text is decoded, so its
    # length cannot reliably describe the width of its source spelling.
    lexer: Lexer = Lexer(src)
    diag.enter("lexer", "E1001", "Check indentation, quotes and escape sequences.")
    tokens: list[Tok] = []
    try:
        tokens = lexer.run()
    except ValueError as problem:
        if str(problem) == "bad indentation":
            diag.span(lexer.line, 1, lexer.line, lexer.col())
        else:
            diag.span(lexer.tok_line, lexer.tok_col, lexer.line, lexer.col())
        raise
    diag.enter("parser", "E1002", "Check the highlighted token and the preceding statement.")
    parser: Parser = Parser(tokens)
    try:
        return parser.parse()
    except ValueError:
        pos: int = parser.pos
        if pos >= len(tokens):
            pos = len(tokens) - 1
        if pos >= 0:
            tok: Tok = tokens[pos]
            width: int = len(tok.text)
            if tok.kind in ("STRING", "BYTES", "FSTRING", "TSTRING"):
                width = 1
            diag.span(tok.line, tok.col, tok.line, tok.col + width)
        raise


def pc_debug_options(ctx: ModuleContext) -> None:
    # Imports keep normal optimization and cache keys. Debug one entry at a
    # time, so an import cannot overwrite its parent’s snapshots.
    if ctx.identity.entry == 0:
        return
    ctx.diagnostic.enter("options", "E4001", "Use a valid pass prefix and an existing dump directory.")
    ctx.dump_dir = cli_env("PYADAMAS_DUMP_DIR")
    if ctx.dump_dir and not os.path.isdir(ctx.dump_dir):
        raise ValueError("not a dump directory: " + ctx.dump_dir)
    ctx.pass_trace = cli_env("PYADAMAS_PASS_TRACE") == "1"
    if ctx.pass_trace and ctx.build.json_errors:
        raise ValueError("use PYADAMAS_PASS_TRACE separately from --diagnostics=json")
    limit: str = cli_env("PYADAMAS_PASS_LIMIT")
    if limit:
        if ctx.build.passes != "pipe" and ctx.build.passes != "pipe3":
            raise ValueError("PYADAMAS_PASS_LIMIT requires -O2, -O3, --opt=pipe or --opt=pipe3")
        if len(limit) > 9:
            raise ValueError("invalid PYADAMAS_PASS_LIMIT: " + limit)
        for ch in limit:
            if ch < "0" or ch > "9":
                raise ValueError("invalid PYADAMAS_PASS_LIMIT: " + limit)
        ctx.pass_limit = int(limit)
        pipeline: list[str] = opt_pipeline_plan(ctx.build.passes, ctx.build.strict)
        if ctx.pass_limit > len(pipeline):
            raise ValueError("PYADAMAS_PASS_LIMIT exceeds pipeline length " + str(len(pipeline)))


def pc_snapshot(ctx: ModuleContext, filename: str, text: str) -> None:
    if ctx.dump_dir:
        path: str = ctx.dump_dir + "/" + filename
        try:
            output = open(path, "w")
            output.write(text)
            output.close()
        except OSError:
            ctx.diagnostic.enter("dump", "E4006", "Choose a writable dump directory.")
            raise ValueError("cannot write dump: " + path)


def pc_snapshot_tree(ctx: ModuleContext, filename: str, tree: Node) -> None:
    if ctx.dump_dir:
        lines: list[str] = []
        dump_node(tree, 0, lines)
        pc_snapshot(ctx, filename, chr(10).join(lines) + chr(10))


def pc_stage_timing(ctx: ModuleContext, stage: str, start: float, end: float) -> None:
    if ctx.pass_trace:
        elapsed: int = int((end - start) * 1000000.0 + 0.5)
        sys.stderr.write("stage-trace name=" + stage + " us=" + str(elapsed) + chr(10))
