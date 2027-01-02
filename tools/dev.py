"""Small development checks compiled by PyAdamas itself."""
import os
import sys
import subprocess


def read_lines(path: str) -> list[str]:
    handle = open(path, "r")
    text: str = handle.read()
    handle.close()
    return text.split(chr(10))


def is_word(c: str) -> bool:
    return c == "_" or "a" <= c <= "z" or "A" <= c <= "Z" or "0" <= c <= "9"


def has_word(line: str, key: str) -> bool:
    start: int = 0
    while start < len(line):
        pos: int = line.find(key, start)
        if pos < 0:
            return False
        end: int = pos + len(key)
        if (pos == 0 or not is_word(line[pos-1])) and (end == len(line) or not is_word(line[end])):
            return True
        start = end
    return False


def refs(key: str, paths: list[str]) -> int:
    if not key:
        return 2
    found: bool = False
    for path in paths:
        for index, raw in enumerate(read_lines(path)):
            line: str = raw.strip()
            if not line.startswith("#") and has_word(line, key):
                print(path + ":" + str(index + 1) + ": " + line)
                found = True
    return 0 if found else 1


def registers(line: str) -> list[str]:
    # Skip quoted literals and comments; % inside them is not a register.
    result: list[str] = []
    quote: str = ""
    i: int = 0
    while i < len(line):
        char: str = line[i]
        if quote:
            if char == chr(92):
                i += 1
            elif char == quote:
                quote = ""
        elif char == chr(34) or char == chr(39):
            quote = char
        elif char == ";":
            break
        elif char == "%":
            end: int = i + 1
            while end < len(line) and "0" <= line[end] <= "9":
                end += 1
            if end > i + 1:
                result.append(line[i:end])
                i = end - 1
        i += 1
    return result


def resource_step(code: str, state: dict[str, str]) -> str:
    # Locations (%register / sSlot) map to the same acquisition token.
    parts: list[str] = code.split(" ")
    if len(parts) == 3 and parts[0] == "store.slot":
        state[parts[1][:-1]] = state.get(parts[2], "")
        return ""
    if len(parts) < 4 or parts[1] != "=":
        return ""
    dst: str = parts[0]
    if dst.startswith("%"):
        state[dst] = ""
        if parts[2] == "load.slot":
            state[dst] = state.get(parts[3], "")
        elif parts[2] == "slot.addr":
            state[parts[3]] = ""
        elif parts[2] == "call.rt" and parts[3] in ("pa_handler_push()", "pa_rc_mark()"):
            token: str = parts[3] + dst
            state[dst] = token
            state[token] = "live"
        return ""
    if parts[2] != "call.rt":
        return ""
    call: str = parts[3]
    pos: int = call.find("(")
    if pos < 0 or not call.endswith(")"):
        return ""
    op: str = call[:pos]
    key: str = call[pos + 1:-1]
    origin: str = state.get(key, "")
    if op == "pa_rc_cleanup" and origin.startswith("pa_handler_push"):
        return "handler used as RC mark: " + key
    if op in ("pa_handler_leave", "pa_handler_discard", "pa_handler_free"):
        if origin.startswith("pa_rc_mark"):
            return "RC mark used as handler: " + key
        if origin.startswith("pa_handler_push"):
            if state.get(origin, "") == "released":
                return "handler released twice: " + key
            state[origin] = "released"
    return ""


def resource_flow(blocks: list[list[str]], edges: list[list[int]]) -> list[str]:
    # Intersect facts at joins. Diagnose only after convergence, never on first arrival.
    incoming: list[dict[str, str]] = []
    for block in blocks:
        initial: dict[str, str] = {}
        incoming.append(initial)
    errors: list[str] = []
    if not blocks:
        return errors
    pending: list[int] = [0]
    seen: set[int] = set()
    seen.add(0)
    while pending:
        index: int = pending.pop()
        state: dict[str, str] = incoming[index].copy()
        for line in blocks[index]:
            resource_step(line, state)
        for target in edges[index]:
            if target < 0 or target >= len(blocks):
                continue
            if target not in seen:
                seen.add(target)
                incoming[target] = state.copy()
                pending.append(target)
            else:
                changed: bool = False
                previous: dict[str, str] = incoming[target]
                for key in previous:
                    if previous[key] and previous[key] != state.get(key, ""):
                        previous[key] = ""
                        changed = True
                if changed:
                    pending.append(target)
    for bi, instructions in enumerate(blocks):
        if bi in seen:
            final: dict[str, str] = incoming[bi]
            for offset, text in enumerate(instructions):
                reason: str = resource_step(text, final)
                if reason:
                    errors.append("bb" + str(bi) + " instruction " + str(offset) + ": " + reason + ": " + text)
    return errors


def check_resource_blocks(lines: list[str]) -> int:
    blocks: list[list[str]] = []
    edges: list[list[int]] = []
    function: str = ""
    errors: int = 0
    stopped: bool = False
    for raw in lines:
        code: str = raw.split(";")[0].strip()
        if code.startswith("func "):
            function = code
            blocks.clear()
            edges.clear()
            stopped = False
        elif code == "}" and function:
            for error in resource_flow(blocks, edges):
                print(function + " " + error)
                errors += 1
            function = ""
        elif function and code.startswith("bb"):
            if blocks and not stopped:
                edges[-1].append(len(blocks))
            body: list[str] = []
            targets: list[int] = []
            blocks.append(body)
            edges.append(targets)
            stopped = False
        elif function and blocks and code and not stopped:
            blocks[-1].append(code)
            op: str = code.split(" ")[0]
            if op in ("jump", "branch"):
                for word in code.replace(",", " ").split(" "):
                    if word.startswith("bb") and word[2:].isdigit():
                        edges[-1].append(int(word[2:]))
            if op in ("jump", "branch", "return", "gen.done", "gen.await", "gen.yield", "gen.rethrow"):
                stopped = True
    return errors


def count_ir_errors(path: str) -> int:
    function: str = ""
    block: str = ""
    blocks: list[str] = []
    edges: list[str] = []
    origins: list[str] = []
    defined: set[str] = set()
    uses: list[str] = []
    locations: list[str] = []
    count: int = 0
    errors: int = check_resource_blocks(read_lines(path))
    for index, raw in enumerate(read_lines(path)):
        line: str = raw.strip()
        where: str = path + ":" + str(index + 1)
        if line.startswith("func "):
            if function:
                print(where + ": missing } for " + function)
                errors += 1
            function = line
            block = ""
            blocks.clear()
            edges.clear()
            origins.clear()
            defined.clear()
            uses.clear()
            locations.clear()
            count += 1
        elif line == "}" and function:
            # Blocks need not be in execution order. Resolve references at function end.
            for pos, reg in enumerate(uses):
                if reg not in defined:
                    print(locations[pos] + ": undefined register " + reg)
                    errors += 1
            if not blocks:
                print(where + ": no blocks: " + function)
                errors += 1
            for i, target in enumerate(edges):
                if target not in blocks:
                    print(origins[i] + ": unknown target " + target)
                    errors += 1
            function = ""
        elif function and line.startswith("bb"):
            block = line.split(" ")[0]
            if block in blocks:
                print(where + ": duplicate " + block + " in " + function)
                errors += 1
            blocks.append(block)
        if function and block and not line.startswith("bb"):
            for number, register in enumerate(registers(line)):
                if number == 0 and line.startswith(register + " = "):
                    defined.add(register)
                else:
                    uses.append(register)
                    locations.append(where + ": " + function + " " + block)
        if function and (line.startswith("jump ") or line.startswith("branch ")):
            expected: int = 1 if line.startswith("jump ") else 2
            targets: int = 0
            for token in line.split(";")[0].replace(",", " ").split(" "):
                if token.startswith("bb"):
                    edges.append(token)
                    origins.append(where + ": " + function + " " + block + " " + line)
                    targets += 1
            if not block or targets != expected:
                print(where + ": malformed edge in " + function + ": " + line)
                errors += 1
    if function or not count:
        print(path + ": missing or incomplete function " + function)
        errors += 1
    print(path + ": functions=" + str(count) + " errors=" + str(errors))
    return errors


def direct_callers(key: str, paths: list[str]) -> int:
    if not key:
        return 2
    found: bool = False
    for path in paths:
        owner: str = "<module>"
        for index, raw in enumerate(read_lines(path)):
            line: str = raw.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("def ") or line.startswith("async def "):
                owner = line.split("(")[0]
                continue
            if raw == line:
                owner = "<module>"
            if key not in line:
                continue
            quote: str = ""
            i: int = 0
            while i < len(line):
                c: str = line[i]
                if quote:
                    if c == chr(92):
                        i += 1
                    elif c == quote:
                        quote = ""
                elif c == chr(34) or c == chr(39):
                    quote = c
                elif c == "#":
                    break
                elif is_word(c):
                    start: int = i
                    while i < len(line) and is_word(line[i]):
                        i += 1
                    if line[start:i] == key and not line[:start].rstrip().endswith(".") and line[i:].lstrip().startswith("("):
                        print(path + ":" + str(index + 1) + ": " + owner + " -> " + key)
                        found = True
                        break
                    continue
                i += 1
    return 0 if found else 1


def definitions(key: str, paths: list[str]) -> int:
    found: bool = False
    for path in paths:
        for index, raw in enumerate(read_lines(path)):
            line: str = raw.strip()
            if line.startswith("async def "):
                line = line[6:]
            if line.startswith("def " + key + "(") or line.startswith("class " + key + "(") or line.startswith("class " + key + ":"):
                print(path + ":" + str(index + 1) + ": " + raw.strip())
                found = True
    return 0 if found else 1


def changed_paths() -> list[str]:
    # NUL separators keep spaces and non-ASCII paths intact. Include staged edits.
    tracked = subprocess.run(["git", "diff", "--name-only", "--no-renames", "-z", "HEAD", "--"], capture_output=True, text=True)
    if tracked.returncode != 0:
        print("git diff failed:", tracked.stderr[:240])
        sys.exit(2)
    new_files = subprocess.run(["git", "ls-files", "--others", "--exclude-standard", "-z"], capture_output=True, text=True)
    if new_files.returncode != 0:
        print("git ls-files failed:", new_files.stderr[:240])
        sys.exit(2)
    paths: list[str] = []
    for path in (tracked.stdout + new_files.stdout).split(chr(0)):
        if path:
            paths.append(path)
    return paths


def standard_cases(module: str) -> list[str]:
    result = subprocess.run(["git", "grep", "-l", "-w", "-F", "-e", module, "--", "tests/run/*.py"], capture_output=True, text=True)
    if result.returncode > 1:
        raise ValueError(result.stderr[:240])
    matches: list[str] = []
    for name in result.stdout.split(chr(10)):
        if name and name.endswith(".py"):
            matches.append(name)
    return matches


class FocusPlan:
    def __init__(self):
        self.cases: list[str] = []
        self.risks: list[str] = []
        self.gaps: list[str] = []

    def add(self, path: str) -> None:
        if not os.path.isfile(path):
            self.gaps.append("missing witness: " + path)
        elif path not in self.cases:
            self.cases.append(path)

    def trigger(self, key: str) -> bool:
        # Explicit mappings include runtime dispatch that the caller index cannot see.
        before: int = len(self.risks)
        if key.startswith("src/lower/call") or "bind_arg" in key or "keyword" in key or "gen_call" in key:
            self.risks.append("binding")
        if "rt_list" in key or "rt_dict" in key or "rt_any" in key or "rt_dyn" in key or "compare" in key:
            self.risks.append("numeric")
        if "rt_list" in key or "rt_dict" in key or "rt_rc" in key or "rt_gc" in key or "frame" in key or "ownership" in key:
            self.risks.append("ownership")
        if "sort" in key:
            self.risks.append("sort")
        if "machine_abi" in key or "classify_args" in key or "win_abi" in key:
            self.risks.append("abi")
        if key.startswith("src/lower/match") or "gen_match" in key:
            self.risks.append("match")
        if "bce" in key:
            self.risks.append("bounds")
        if key.startswith("src/lower/gen") or key.startswith("src/lower/async") or "gen_close" in key:
            self.risks.append("generator")
        if key.startswith("src/lower/stmt") or key.startswith("src/lower/exc") or "finally" in key:
            self.risks.append("transfer")
        if key.startswith("src/lower/expr") or key.startswith("src/lower/op_"):
            self.risks.append("expression")
        return len(self.risks) != before

    def witnesses(self, risk: str, names: str, observation: str) -> None:
        if risk in self.risks:
            print("risk:", risk, observation)
            for name in names.split():
                self.add("tests/run/" + name + ".py")


def plan_cases(paths: list[str], automatic: bool) -> FocusPlan:
    plan = FocusPlan()
    sources: list[str] = []
    modules: list[str] = []
    for raw in sorted(paths):
        path: str = raw.replace(chr(92), "/")
        if path.startswith("./"):
            path = path[2:]
        if path.startswith("tests/run/") and path.endswith(".py") and "/" not in path[10:]:
            plan.add(path)
        elif path.startswith("stdlib/") and path.endswith(".py"):
            module: str = path[7:-3].split("/")[0]
            matches: list[str] = []
            if module and module != "__init__":
                matches = standard_cases(module)
            if not matches:
                plan.gaps.append(path)
            for test in matches:
                modules.append(test)
        elif path.startswith("src/") or path.startswith("runtime/"):
            mapped: bool = plan.trigger(path)
            shared: bool = path.endswith(".h") or path.startswith("src/shared/") or "layout" in path or "protocol" in path
            if not mapped or shared or not os.path.isfile(path):
                plan.gaps.append(path)
            if path.endswith(".py") or path.endswith(".c"):
                sources.append(path)
        elif not path.startswith("docs/") and not path.endswith(".md"):
            plan.gaps.append(path)
    if automatic and sources:
        args: list[str] = [sys.executable, "-B", "tools/impact.py", "--signals"]
        result = subprocess.run(args + sources, capture_output=True, text=True)
        if result.returncode != 0:
            plan.gaps.append("symbol/caller index unavailable")
        for signal in result.stdout.split(chr(10)):
            words: list[str] = signal.split()
            if len(words) >= 2:
                matched: bool = plan.trigger(words[1])
                if len(words) == 3 and plan.trigger(words[2]):
                    matched = True
                if matched:
                    print("trigger:", signal)
    # Fixed failure-family order until marginal costs are available.
    plan.witnesses("binding", "star_argument_order call_keyword_conflicts call_binding_errors", "argument order and stop points; compile_suite for rejection")
    plan.witnesses("numeric", "dynamic_numeric_precision container_numeric_precision", "compare and lookup; differential for Python-compatible values")
    plan.witnesses("ownership", "rc_ownership_transfer gc_iterator_frame_roots", "live roots and transfer; ASan for lifetime changes")
    plan.witnesses("sort", "sort_nested_comparator sort_path_key sort_merge_workspace", "reentrancy, keys and stability; inject workspace failures in test_codegen")
    plan.witnesses("abi", "vcall_sysv_abi struct_aggregate_abi", "registers and stack: bootstrap/test_build.py -k test_machine_abi_argument_banks; verify native targets separately")
    plan.witnesses("match", "match_class_patterns", "pattern control flow; verify rejection separately")
    plan.witnesses("bounds", "bce_affine while_bound_bce", "index bounds; verify forbidden transforms in test_bce_safety")
    plan.witnesses("generator", "generator_close_order generator_frame_binding", "close order and frame lifetime; verify IR roots")
    plan.witnesses("transfer", "finally_transfer", "finally exit edges; verify IR cleanup")
    plan.witnesses("expression", "short_circuit_mixed_operands dynamic_typed_boundaries", "evaluation and coercion; inspect IR on path changes")
    # Broad neighbors are complementary, never a substitute for unmapped changes.
    for source in sources:
        if source.startswith("src/lower/base"):
            plan.add("tests/run/short_circuit_mixed_operands.py")
            plan.add("tests/run/finally_transfer.py")
        elif source.startswith("src/opt/") or source.startswith("src/ir/"):
            plan.add("tests/run/opt_semantics_uninit_local.py")
            plan.add("tests/run/dynamic_typed_boundaries.py")
    for case in modules:
        plan.add(case)
    if plan.gaps:
        print("uncovered: --smoke fallback; review dynamic dispatch, macros and shared protocols:", ", ".join(plan.gaps))
    elif sources:
        print("heuristic only: review dynamic dispatch, macros and shared protocols separately")
    return plan


def select_cases(paths: list[str]) -> list[str]:
    return plan_cases(paths, False).cases


def focus(paths: list[str], automatic: bool = False) -> int:
    plan = plan_cases(paths, automatic)
    if "abi" in plan.risks:
        model = subprocess.run([sys.executable, "-B", "bootstrap/test_build.py", "ReentrantLowerTests.test_machine_abi_argument_banks"])
        if model.returncode != 0:
            return model.returncode
    args: list[str] = ["bash", "tools/checkall.sh"]
    names: list[str] = []
    for path in plan.cases:
        names.append(path.split("/")[-1])
    if plan.gaps and names:
        # --smoke and --case are exclusive. Expand the runner manifest, not a copy.
        script: str = "import sys; sys.path.insert(0, 'tools'); import selfhost_standalone as s; print(*(p.name for p in s.select_cases(subset='smoke')), sep=chr(10))"
        smoke = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True)
        if smoke.returncode != 0 or not smoke.stdout.strip():
            print("cannot expand smoke:", smoke.stderr[:240])
            return 2
        for name in smoke.stdout.split(chr(10)):
            if name and name not in names:
                names.append(name)
    if names:
        print("focused cases:", len(names))
        for name in names:
            args.append("--case")
            args.append(name)
    elif plan.gaps:
        args.append("--smoke")
    else:
        print("No focused tests. Specify a test path or use checkall.sh --smoke.")
        return 2
    result = subprocess.run(args)
    if result.returncode != 0:
        print("retain input, compiler/runtime IDs, seed, target, triggers and O0/O2 output; replay ordinary cases with --case")
    return result.returncode


def expected_lines(path: str) -> list[str]:
    expected: list[str] = []
    active: bool = False
    for line in read_lines(path):
        if line == "# --- expect ---":
            active = True
        elif active and line.startswith("# "):
            expected.append(line[2:])
        elif active and line == "#":
            expected.append("")
    return expected


def run_cases(compiler: str, paths: list[str], automatic: bool = False) -> int:
    plan = plan_cases(paths, automatic)
    cases: list[str] = plan.cases
    if not cases:
        print("No focused cases; specify tests/run/NAME.py or run the full gate.")
        return 2
    for path in cases:
        expected: list[str] = expected_lines(path)
        if not expected:
            print(path + ": missing non-empty expect fixture")
            return 2
        for opt in ["-O0", "-O2"]:
            result = subprocess.run([compiler, "run", opt, path], capture_output=True, text=True)
            if result.returncode != 0:
                print(path, opt, "exit", result.returncode, result.stderr[:400])
                return 1
            actual: str = result.stdout.replace(chr(13) + chr(10), chr(10))
            wanted: str = chr(10).join(expected) + chr(10)
            if actual != wanted:
                lines: list[str] = actual.split(chr(10))
                for index, value in enumerate(expected):
                    if index >= len(lines) or lines[index] != value:
                        print(path, opt, "first difference at line", index + 1, "expected:", value[:160])
                        if index < len(lines):
                            print("actual:", lines[index][:160])
                        return 1
                print(path, opt, "unexpected trailing output or newline")
                return 1
        print("ok O0/O2", path)
    if plan.gaps:
        print("partial coverage: use focus for the --smoke fallback")
        return 2
    print("passed:", len(cases))
    return 0


def affected(paths: list[str], automatic: bool = False) -> int:
    plan = plan_cases(paths, automatic)
    for case_path in plan.cases:
        print("case:", case_path)
    compiler: bool = False
    runtime: bool = False
    full: bool = False
    for raw in paths:
        path: str = raw.replace(chr(92), "/")
        if path.startswith("tests/run/") and path.endswith(".py"):
            continue
        elif path.startswith("src/"):
            compiler = True
        elif path.startswith("runtime/"):
            runtime = True
        elif not path.startswith("docs/") and not path.endswith(".md"):
            full = True
    if runtime:
        print("runtime: ASan")
    if full:
        print("gate: --release")
    elif compiler or runtime:
        print("gate: --merge")
    else:
        print("gate: --quick")
    return 0


def check_fixtures() -> int:
    valid: int = count_ir_errors("tests/dev_ir_valid.ir")
    invalid: int = count_ir_errors("tests/dev_ir_invalid.ir")
    clean: int = count_ir_errors("tests/dev_ir_resources_valid.ir")
    broken: int = count_ir_errors("tests/dev_ir_resources_invalid.ir")
    if valid != 0 or invalid != 3 or clean != 0 or broken != 4:
        print("IR fixture validation failed")
        return 1
    print("IR fixtures: ok")
    return 0


def probe(compiler: str) -> int:
    cases: list[str] = ["tools/seed_probe.py", "tests/run/short_circuit_mixed_operands.py",
                        "tests/run/generator_frame_binding.py", "tests/run/class_body_alias.py"]
    failures: int = 0
    for path in cases:
        expected: str = "mixed short circuit: ok" + chr(10)
        if path.startswith("tests/"):
            expected = chr(10).join(expected_lines(path)) + chr(10)
        for opt in ["-O0", "-O2"]:
            result = subprocess.run([compiler, "run", opt, path], capture_output=True, text=True)
            output: str = result.stdout.replace(chr(13) + chr(10), chr(10))
            if result.returncode != 0:
                failures += 1
                print("FAIL", opt, path, "exit", result.returncode, result.stderr[:180])
            elif output != expected:
                failures += 1
                print("FAIL", opt, path, "output differs:", output[:160])
            else:
                print("ok", opt, path)
    print("probe failures:", failures, "of", len(cases) * 2)
    return 1 if failures else 0


def diagnose(paths: list[str]) -> int:
    # Keep the first actionable diagnostic and its context instead of the full build log.
    failed: bool = False
    for path in paths:
        lines: list[str] = read_lines(path)
        for index, line in enumerate(lines):
            message: str = line.lower()
            if ("error:" in message or "failed:" in message or "segmentation fault" in message
                    or "mismatch" in message or "unsupported:" in message
                    or message.startswith("fail ") or " fail " in message):
                print(path + ":" + str(index + 1) + ": " + line[:400])
                for offset in range(1, 4):
                    if index + offset < len(lines):
                        print(lines[index + offset][:400])
                failed = True
                break
    return 1 if failed else 0


def fingerprints(path: str) -> int:
    # Report a review list only. Registration remains an explicit change.
    group: str = ""
    groups: int = 0
    mismatches: int = 0
    complete: bool = False
    for raw in read_lines(path):
        line: str = raw.strip()
        if line.startswith("== "):
            group = line.split(" ")[1]
        elif line.startswith("parts=") and "rebuilt sha256=" in line:
            if not group:
                print("missing group header")
                return 2
            groups += 1
            digest: str = line.split("rebuilt sha256=")[1][:16]
            if "MISMATCH" in line:
                print(group + ": review rebuilt sha256=" + digest)
                mismatches += 1
            group = ""
        elif line.startswith("selfhost_split_check: OK"):
            complete = True
    print("groups:", groups, "mismatches:", mismatches)
    if mismatches:
        return 1
    if not complete or not groups or group:
        print("incomplete or failed split check; inspect the original log")
        return 2
    return 0


def fingerprint_patch(log: str, group: str, reason: str) -> int:
    # Emit a reviewable unified diff. Never write the checker or approve a hash here.
    if not reason.strip() or chr(10) in reason or chr(13) in reason:
        return 2
    current: str = ""
    digest: str = ""
    for raw in read_lines(log):
        row: str = raw.strip()
        if row.startswith("== "):
            current = row.split(" ")[1]
        elif current == group and row.startswith("parts=") and "MISMATCH" in row:
            if digest or "rebuilt sha256=" not in row:
                return 2
            digest = row.split("rebuilt sha256=")[1].split(" ")[0]
    if len(digest) != 16:
        return 2
    for char in digest:
        if char not in "0123456789abcdef":
            return 2
    path: str = "tools/selfhost_split_check.py"
    source: list[str] = read_lines(path)
    quote: str = chr(34)
    slash: str = chr(92)
    escaped: str = reason.replace(slash, slash + slash).replace(quote, slash + quote)
    active: bool = False
    for index, line in enumerate(source):
        if line.startswith("    " + quote) and (quote + ":") in line:
            active = line.startswith("    " + quote + group + quote + ":")
        if active and len(line.strip()) == 20 and line.strip().endswith(quote + "),"):
            if digest == line.strip()[1:17] or index < 1 or index + 1 >= len(source):
                return 2
            indent: str = line[:len(line) - 20]
            print("--- a/" + path)
            print("+++ b/" + path)
            print("@@ -" + str(index) + ",3 +" + str(index) + ",5 @@")
            print(" " + source[index - 1])
            print("-" + line)
            print("+" + line[:-2] + ",")
            print("+" + indent + quote + escaped + quote + ",")
            print("+" + indent + quote + digest + quote + "),")
            print(" " + source[index + 1])
            return 0
    return 2


def main(args: list[str]) -> int:
    if len(args) >= 2 and args[1] == "focus":
        if len(args) == 2:
            return focus(changed_paths(), True)
        return focus(args[2:])
    if len(args) == 5 and args[1] == "fingerprint-patch":
        return fingerprint_patch(args[2], args[3], args[4])
    if len(args) >= 4 and args[1] == "callers":
        return direct_callers(args[2], args[3:])
    if len(args) == 3 and args[1] == "fingerprints":
        return fingerprints(args[2])
    if len(args) == 3 and args[1] == "probe":
        return probe(args[2])
    if len(args) >= 3 and args[1] == "diagnose":
        return diagnose(args[2:])
    if len(args) == 3 and args[1] == "test":
        return run_cases(args[2], changed_paths(), True)
    if len(args) == 2 and args[1] == "affected":
        changes: list[str] = changed_paths()
        if not changes:
            print("No local changes.")
            return 0
        return affected(changes, True)
    if len(args) >= 4 and args[1] == "test":
        return run_cases(args[2], args[3:])
    if len(args) >= 4 and args[1] == "defs":
        return definitions(args[2], args[3:])
    if len(args) == 2 and args[1] == "selftest":
        return check_fixtures()
    if len(args) >= 3 and args[1] == "affected":
        return affected(args[2:])
    if len(args) >= 4 and args[1] == "refs":
        return refs(args[2], args[3:])
    if len(args) >= 3 and args[1] == "ir":
        failed: int = 0
        for path in args[2:]:
            if count_ir_errors(path):
                failed = 1
        return failed
    print("usage: dev selftest | dev refs NAME FILE... | dev defs NAME FILE... | dev ir FILE...")
    print("       dev fingerprint-patch LOG GROUP REASON")
    print("       dev callers NAME FILE...")
    print("       dev probe COMPILER | dev diagnose LOG... | dev fingerprints LOG")
    print("       dev focus [PATH...]")
    print("       dev affected [PATH...] | dev test COMPILER [PATH...]")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
