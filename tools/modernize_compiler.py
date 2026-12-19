#!/usr/bin/env python3
"""Preview conservative selfhost rewrites. --write is explicit; never changes split hashes."""
import argparse
import ast
import difflib
from collections import Counter, defaultdict
from pathlib import Path

import selfhost_manifest as manifest


def name(node, text):
    return isinstance(node, ast.Name) and node.id == text


def bit(node):
    return isinstance(node, ast.Constant) and type(node.value) is int and node.value in (0, 1)


def control_test(node, parents):
    # A BoolOp used as a value can return an original operand, not just truth.
    while isinstance(parents[node], ast.BoolOp):
        node = parents[node]
    parent = parents[node]
    return (isinstance(parent, (ast.If, ast.While, ast.IfExp)) and parent.test is node
            or isinstance(parent, ast.UnaryOp) and isinstance(parent.op, ast.Not))


def flag_edits(key, refs, parents):
    """One annotated local, literal writes, no escapes or numeric reads."""
    edits = []
    declarations = reads = 0
    for ref in refs:
        p = parents[ref]
        if isinstance(ref.ctx, ast.Store):
            if isinstance(p, ast.AnnAssign) and p.simple and name(p.annotation, "int"):
                declarations += 1
                edits.append((p.annotation, "bool"))
            elif not isinstance(p, ast.Assign) or len(p.targets) != 1:
                return []
            if not bit(p.value):
                return []
            edits.append((p.value, str(bool(p.value.value))))
        elif not isinstance(ref.ctx, ast.Load):
            return []
        elif control_test(ref, parents):
            reads += 1
        elif (isinstance(p, ast.Compare) and p.left is ref and len(p.ops) == 1
              and isinstance(p.ops[0], (ast.Eq, ast.NotEq)) and bit(p.comparators[0])
              and control_test(p, parents)):
            reads += 1
            negative = (p.comparators[0].value == 0) != isinstance(p.ops[0], ast.NotEq)
            edits.append((p, "not " + key if negative else key))
        else:
            return []
    return edits if declarations == 1 and reads else []


def loop_edits(init, loop, refs, typed_lists, lines):
    """Only replace private cursors over stable list lengths; keep indexed access."""
    if not (isinstance(init, ast.AnnAssign) and init.simple and name(init.annotation, "int")
            and bit(init.value) and init.value.value == 0 and isinstance(loop, ast.While)
            and not loop.orelse and len(loop.body) >= 2 and loop.lineno == init.lineno + 1):
        return []
    key = init.target.id
    test, step = loop.test, loop.body[-1]
    if not (isinstance(test, ast.Compare) and name(test.left, key) and len(test.ops) == 1
            and isinstance(test.ops[0], ast.Lt) and isinstance(step, ast.AugAssign)
            and name(step.target, key) and isinstance(step.op, ast.Add)
            and bit(step.value) and step.value.value == 1):
        return []
    bound = test.comparators[0]
    if not (isinstance(bound, ast.Call) and name(bound.func, "len") and not bound.keywords
            and len(bound.args) == 1 and isinstance(bound.args[0], ast.Name)
            and bound.args[0].id in typed_lists):
        return []
    seq = bound.args[0].id
    for ref in refs[key]:
        if ref is init.target or ref is step.target:
            continue
        if not isinstance(ref.ctx, ast.Load) or not loop.lineno <= ref.lineno < step.lineno:
            return []  # Includes reads of the terminal value after the loop.
    for stmt in loop.body[:-1]:
        for n in ast.walk(stmt):
            if isinstance(n, (ast.Continue, ast.Yield, ast.YieldFrom, ast.Await, ast.Delete,
                              ast.With, ast.Try, ast.AugAssign, ast.NamedExpr, ast.Match)):
                return []
            if isinstance(n, ast.Call) and not name(n.func, "len"):
                return []
            if isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Store):
                return []
            if name(n, seq) and not isinstance(n.ctx, ast.Load):
                return []
    # Match complete statements, not semicolon lists or trailing comments.
    if (lines[init.lineno-1].strip() != ast.unparse(init)
            or lines[loop.lineno-1].strip() != "while " + ast.unparse(test) + ":"
            or lines[step.lineno-1].strip() != ast.unparse(step)):
        return []
    return [(init.lineno, ""), (loop.lineno, f"for {key} in range(len({seq})):"), (step.lineno, "")]


CHECKS = ("member", "choice", "truth", "empty")
RULES = ("clear", "flag", "loop", "iterate", "affix", "predicate") + CHECKS
# Leave control-flow style and loop structure to the reviewer unless requested.
DEFAULT_RULES = ("clear", "flag", "affix", "member", "truth")


def source(node, lines):
    # Callers only pass single-line expressions. AST positions are byte offsets.
    return lines[node.lineno - 1].encode()[node.col_offset:node.end_col_offset].decode()


def affix_edits(test, strings, lines):
    if (test.lineno != test.end_lineno or len(test.ops) != 1
            or not isinstance(test.ops[0], (ast.Eq, ast.NotEq))):
        return []
    sub, literal = test.left, test.comparators[0]
    if not (isinstance(sub, ast.Subscript) and isinstance(sub.value, ast.Name)
            and sub.value.id in strings and isinstance(sub.slice, ast.Slice)
            and sub.slice.step is None and isinstance(literal, ast.Constant)
            and isinstance(literal.value, str) and literal.value and literal.value.isascii()):
        return []
    start, stop = sub.slice.lower, sub.slice.upper
    size = len(literal.value)
    if (start is None or bit(start) and start.value == 0) and (
            isinstance(stop, ast.Constant) and type(stop.value) is int and stop.value == size):
        method = "startswith"
    elif (stop is None and isinstance(start, ast.UnaryOp) and isinstance(start.op, ast.USub)
          and isinstance(start.operand, ast.Constant) and type(start.operand.value) is int
          and start.operand.value == size):
        method = "endswith"
    elif (stop is None and isinstance(start, ast.BinOp) and isinstance(start.op, ast.Sub)
          and unary_call(start.left, "len") and name(start.left.args[0], sub.value.id)
          and isinstance(start.right, ast.Constant) and type(start.right.value) is int
          and start.right.value == size):
        method = "endswith"
    else:
        return []
    call = f"{sub.value.id}.{method}({source(literal, lines)})"
    if isinstance(test.ops[0], ast.NotEq):
        call = f"not {call}"
    return [(test, call)]


def predicate_edits(branch, fallback, lines):
    # Keep the source spelling, including string escapes; never unparse a whole file.
    if not (isinstance(branch, ast.If) and not branch.orelse and len(branch.body) == 1
            and isinstance(branch.body[0], ast.Return) and isinstance(fallback, ast.Return)
            and fallback.lineno == branch.lineno + 2 and fallback.end_lineno == fallback.lineno
            and branch.test.lineno == branch.test.end_lineno == branch.lineno
            and isinstance(branch.test, ast.Compare)):
        return []
    first, last = branch.body[0], fallback
    # Keep reverse branches: equality and inequality need not be complements.
    if not (isinstance(first.value, ast.Constant) and first.value.value is True
            and isinstance(last.value, ast.Constant) and last.value.value is False
            and first.lineno == branch.lineno + 1 and len(branch.test.ops) == 1):
        return []
    expr = source(branch.test, lines)
    if (lines[branch.lineno-1].strip() != f"if {expr}:"
            or any(lines[n.lineno-1].strip() != ast.unparse(n) for n in (first, last))):
        return []
    return [(branch.lineno, "return " + expr), (first.lineno, ""), (last.lineno, "")]


def unary_call(node, func):
    return (isinstance(node, ast.Call) and name(node.func, func)
            and not node.keywords and len(node.args) == 1)


def iteration_edits(loop, typed_lists, refs, blocked, lines):
    if not (isinstance(loop.target, ast.Name) and unary_call(loop.iter, "range")
            and unary_call(loop.iter.args[0], "len") and not loop.orelse):
        return []
    seq = loop.iter.args[0].args[0]
    if not isinstance(seq, ast.Name) or seq.id not in typed_lists:
        return []
    key = loop.target.id
    header = f"for {key} in range(len({seq.id})):"
    if key == seq.id or key in blocked or lines[loop.lineno-1].strip() != header:
        return []
    if any(not loop.lineno <= use.lineno <= loop.end_lineno for use in refs[key]):
        return []
    loads = []
    for stmt in loop.body:
        for n in ast.walk(stmt):
            if isinstance(n, (ast.Yield, ast.YieldFrom, ast.Await, ast.With, ast.Try,
                              ast.AugAssign, ast.Delete, ast.NamedExpr, ast.JoinedStr, ast.For)):
                return []
            if isinstance(n, ast.Call) and not unary_call(n, "len"):
                return []
            if isinstance(n, (ast.Attribute, ast.Subscript)) and isinstance(n.ctx, ast.Store):
                return []
            if isinstance(n, ast.Name) and n.id in (seq.id, key) and not isinstance(n.ctx, ast.Load):
                return []
            if isinstance(n, ast.Subscript) and name(n.value, seq.id) and name(n.slice, key):
                loads.append(n)
    if not loads:
        return []
    indexed = len(refs[key]) > len(loads) + 1
    item = "item"
    if item in refs or item in blocked:
        item = seq.id + "_item"
    if item in refs or item in blocked:
        return []
    # Reserve the binding across loops, including loops of different element types.
    blocked.add(item)
    header = f"for {key}, {item} in enumerate({seq.id}):" if indexed else f"for {item} in {seq.id}:"
    return [(loop.lineno, header)] + [(n, item) for n in loads]



def simple_checks(fn, nodes, refs, parents, lines, rule):
    # Only trust primitive annotations and bindings that cannot change type.
    types = {}
    for n in nodes:
        if isinstance(n, ast.arg):
            types[n.arg] = n.annotation
        elif isinstance(n, ast.AnnAssign) and n.simple:
            types[n.target.id] = n.annotation
    for key in list(types):
        stores = [r for r in refs[key] if not isinstance(r.ctx, ast.Load)]
        if any(not isinstance(parents[r], ast.AnnAssign) for r in stores) or len(stores) > 1:
            del types[key]
    if rule == "member":
        yield from member_checks(fn, refs, types, lines)
        return
    for n in nodes:
        if not isinstance(n, (ast.Compare, ast.BoolOp)) or n.lineno != n.end_lineno:
            continue
        if not control_test(n, parents) or isinstance(parents[n], ast.UnaryOp):
            continue
        if rule == "choice" and isinstance(n, ast.BoolOp):
            op = ast.Eq if isinstance(n.op, ast.Or) else ast.NotEq
            first = n.values[0]
            if not isinstance(first, ast.Compare) or not isinstance(first.left, ast.Name):
                continue
            key = first.left.id
            if not name(types.get(key), "str"):
                continue
            if all(isinstance(v, ast.Compare) and len(v.ops) == 1 and isinstance(v.ops[0], op)
                   and name(v.left, key) and isinstance(v.comparators[0], ast.Constant)
                   and type(v.comparators[0].value) is str for v in n.values):
                values = ", ".join(source(v.comparators[0], lines) for v in n.values)
                operator = "in" if op is ast.Eq else "not in"
                yield [(n, f"{key} {operator} ({values})")]
        if not isinstance(n, ast.Compare) or len(n.ops) != 1:
            continue
        left, right, op = n.left, n.comparators[0], n.ops[0]
        if (rule == "truth" and isinstance(left, ast.Name) and name(types.get(left.id), "bool")
                and isinstance(op, (ast.Eq, ast.NotEq)) and isinstance(right, ast.Constant)
                and type(right.value) is bool):
            negative = right.value == isinstance(op, ast.NotEq)
            yield [(n, ("not " if negative else "") + left.id)]
        # Keep explicit length guards in short-circuit expressions: the seed may
        # test a list pointer rather than its length before an indexed read.
        if (rule == "empty" and isinstance(parents[n], (ast.If, ast.While))
                and unary_call(left, "len") and isinstance(left.args[0], ast.Name)
                and bit(right) and right.value == 0 and isinstance(op, (ast.Eq, ast.NotEq, ast.Gt))
                and "len" not in types and not any(isinstance(r.ctx, ast.Store) for r in refs["len"])):
            key = left.args[0].id
            ty = types.get(key)
            if name(ty, "str") or isinstance(ty, ast.Subscript) and name(ty.value, "list"):
                yield [(n, ("not " if isinstance(op, ast.Eq) else "") + key)]


def member_checks(fn, refs, types, lines):
    # Only a terminal search with a private cursor and a definitely bound needle.
    if len(fn.body) < 2 or not name(fn.returns, "bool"):
        return
    loop, fallback = fn.body[-2:]
    if not (isinstance(loop, ast.For) and not loop.orelse and len(loop.body) == 1
            and isinstance(loop.target, ast.Name) and isinstance(loop.iter, ast.Name)
            and len(refs[loop.target.id]) == 2 and isinstance(fallback, ast.Return)
            and isinstance(fallback.value, ast.Constant) and fallback.value.value is False):
        return
    branch = loop.body[0]
    if not (isinstance(branch, ast.If) and not branch.orelse and len(branch.body) == 1
            and isinstance(branch.body[0], ast.Return) and isinstance(branch.body[0].value, ast.Constant)
            and branch.body[0].value.value is True and isinstance(branch.test, ast.Compare)):
        return
    test = branch.test
    key = test.comparators[0]
    ty = types.get(loop.iter.id)
    if not (len(test.ops) == 1 and isinstance(test.ops[0], ast.Eq) and name(test.left, loop.target.id)
            and isinstance(key, ast.Name) and any(a.arg == key.id for a in fn.args.args)
            and isinstance(ty, ast.Subscript) and name(ty.value, "list")
            and isinstance(ty.slice, ast.Name) and ty.slice.id in ("int", "str")
            and name(types.get(key.id), ty.slice.id)):
        return
    start = loop.lineno
    if fallback.end_lineno != start + 3 or any("#" in s for s in lines[start-1:start+3]):
        return
    yield [(start, f"return {key.id} in {loop.iter.id}"), (start+1, ""), (start+2, ""), (start+3, "")]


def primitive_list(annotation):
    return (isinstance(annotation, ast.Subscript) and name(annotation.value, "list")
            and isinstance(annotation.slice, ast.Name)
            and annotation.slice.id in ("str", "int", "bool"))


def clear_edits(loop, known, lines):
    # Never collapse coordinated pops or discard an element used for cleanup.
    if loop.orelse or len(loop.body) != 1 or loop.end_lineno != loop.lineno + 1:
        return []
    stmt = loop.body[0]
    if not isinstance(stmt, ast.Expr) or not isinstance(stmt.value, ast.Call):
        return []
    call = stmt.value
    if (call.args or call.keywords or not isinstance(call.func, ast.Attribute)
            or call.func.attr != "pop" or not isinstance(call.func.value, ast.Name)):
        return []
    key = call.func.value.id
    start = loop.lineno
    if (key not in known or lines[start-1].strip() != f"while len({key}) > 0:"
            or lines[start].strip() != f"{key}.pop()"):
        return []
    return [(start, f"{key}.clear()"), (start + 1, "")]


def candidates(fn, lines, rules, module_lists):
    nodes = list(ast.walk(fn))
    if any(isinstance(n, (ast.Global, ast.Nonlocal, ast.Lambda, ast.ClassDef, ast.AsyncFunctionDef,
                          ast.ListComp, ast.DictComp, ast.GeneratorExp, ast.SetComp, ast.Match))
           or isinstance(n, ast.FunctionDef) and n is not fn for n in nodes):
        return
    parents = {child: n for n in nodes for child in ast.iter_child_nodes(n)}
    refs = defaultdict(list)
    blocked = {n.arg for n in nodes if isinstance(n, ast.arg)}
    typed_lists = set()
    for n in nodes:
        if isinstance(n, ast.Name):
            refs[n.id].append(n)
        if isinstance(n, ast.ExceptHandler):
            blocked.add(n.name)
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            return
        if isinstance(n, (ast.arg, ast.AnnAssign)) and isinstance(n.annotation, ast.Subscript):
            if name(n.annotation.value, "list"):
                if isinstance(n, ast.arg):
                    typed_lists.add(n.arg)
                elif n.simple:
                    typed_lists.add(n.target.id)
    if "clear" in rules and "len" not in blocked and not any(
            isinstance(r.ctx, ast.Store) for r in refs["len"]):
        known = module_lists - blocked
        for n in nodes:
            if isinstance(n, ast.arg) and primitive_list(n.annotation):
                known.add(n.arg)
            if isinstance(n, ast.AnnAssign) and n.simple and primitive_list(n.annotation):
                known.add(n.target.id)
        for key in list(known):
            if any(not isinstance(r.ctx, ast.Load) and not isinstance(parents[r], ast.AnnAssign)
                   for r in refs[key]):
                known.remove(key)
        for n in nodes:
            if isinstance(n, ast.While):
                yield "clear", clear_edits(n, known, lines)
    for rule in CHECKS:
        if rule in rules:
            for edits in simple_checks(fn, nodes, refs, parents, lines, rule):
                yield rule, edits
    if "affix" in rules:
        strings = {arg.arg for arg in nodes if isinstance(arg, ast.arg) and name(arg.annotation, "str")}
        strings.update(n.target.id for n in nodes if isinstance(n, ast.AnnAssign) and n.simple
                       and name(n.annotation, "str"))
        for key in list(strings):
            if any(not isinstance(r.ctx, ast.Load) and not isinstance(parents[r], ast.AnnAssign)
                   for r in refs[key]):
                strings.remove(key)
        for n in nodes:
            if not isinstance(n, ast.Compare) or isinstance(parents[n], ast.UnaryOp):
                continue
            if control_test(n, parents) or isinstance(parents[n], ast.Return):
                yield "affix", affix_edits(n, strings, lines)
    if "predicate" in rules and name(fn.returns, "bool"):
        for n in nodes:
            body = getattr(n, "body", None)
            if isinstance(body, list):
                for branch, fallback in zip(body, body[1:]):
                    yield "predicate", predicate_edits(branch, fallback, lines)
    if "iterate" in rules and not ({"range", "len", "enumerate"} & blocked) and not any(
            isinstance(n.ctx, ast.Store) for k in ("range", "len", "enumerate") for n in refs[k]):
        for n in nodes:
            if isinstance(n, ast.For):
                yield "iterate", iteration_edits(n, typed_lists, refs, blocked, lines)
    if "flag" in rules:
        for key, uses in refs.items():
            if key not in blocked:
                yield "flag", flag_edits(key, uses, parents)
    if "loop" in rules and not ({"range", "len"} & blocked) and not any(
            isinstance(n.ctx, ast.Store) for k in ("range", "len") for n in refs[k]):
        for n in nodes:
            body = getattr(n, "body", None)
            if isinstance(body, list):
                for init, loop in zip(body, body[1:]):
                    if isinstance(init, ast.AnnAssign) and init.simple and init.target.id not in blocked:
                        yield "loop", loop_edits(init, loop, refs, typed_lists, lines)


def rewrite(parts, rules):
    # Reparse between passes: a new for-loop can be simplified by the next rule.
    total = Counter()
    # Simplifying an inner loop can expose a previously unsafe-looking outer loop.
    # Each rule strictly removes one of the patterns; never write a partial result.
    while True:
        before = parts
        groups = [(rule,) for rule in RULES if rule not in CHECKS]
        for group in [*groups, CHECKS]:
            active = set(rules).intersection(group)
            if active:
                parts, counts = rewrite_pass(parts, active)
                total.update(counts)
        if parts == before:
            return parts, total


def rewrite_pass(parts, rules):
    # Parse whole groups. AST column offsets count UTF-8 bytes, not characters.
    lengths = [len(part.splitlines(keepends=True)) for part in parts]
    text = "".join(manifest.ensure_nl(part) for part in parts)
    lines = text.splitlines(keepends=True)
    if sum(lengths) != len(lines):
        raise ValueError("empty or ambiguous fragment boundary")
    updates = defaultdict(list)
    counts = Counter()
    body = ast.parse(text).body
    module_lists = {n.target.id for n in body if isinstance(n, ast.AnnAssign)
                    and n.simple and primitive_list(n.annotation) and isinstance(n.value, ast.List)}
    for fn in body:
        if not isinstance(fn, ast.FunctionDef):
            continue
        for rule, edits in candidates(fn, lines, rules, module_lists):
            if not edits or any(not isinstance(n, int) and n.lineno != n.end_lineno for n, _ in edits):
                continue
            for node, replacement in edits:
                if isinstance(node, int):
                    line = lines[node-1]
                    indent = line[:len(line)-len(line.lstrip())]
                    newline = "\r\n" if line.endswith("\r\n") else "\n"
                    replacement = indent + replacement + newline if replacement else ""
                    updates[node-1].append((0, len(line.encode()), replacement))
                else:
                    updates[node.lineno-1].append((node.col_offset, node.end_col_offset, replacement))
            counts[rule] += 1
    for index, replacements in updates.items():
        data = lines[index].encode()
        prev = len(data)
        for start, end, replacement in sorted(replacements, reverse=True):
            if end > prev:
                raise ValueError(f"overlapping edits at line {index+1}")
            data = data[:start] + replacement.encode() + data[end:]
            prev = start
        lines[index] = data.decode()
    out = []
    offset = 0
    for part, size in zip(parts, lengths):
        new = "".join(lines[offset:offset+size])
        out.append(new if part.endswith("\n") else new.removesuffix("\n"))
        offset += size
    ast.parse("".join(manifest.ensure_nl(s) for s in out))
    return out, counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", choices=manifest.GROUPS, action="append")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--rule", choices=RULES, action="append",
                           help="only run selected rules (repeatable); default: " + ", ".join(DEFAULT_RULES))
    selection.add_argument("--all-rules", action="store_true",
                           help="also include optional loop and condition style changes")
    parser.add_argument("--diff", action="store_true")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    rules = RULES if args.all_rules else (args.rule or DEFAULT_RULES)
    changed = {}
    for group in dict.fromkeys(args.group or manifest.GROUPS):
        paths = list(map(Path, manifest.group_paths(group)))
        parts = [p.read_bytes().decode() for p in paths]
        new, counts = rewrite(parts, rules)
        print(group, dict(counts))
        for path, before, after in zip(paths, parts, new):
            if before != after:
                changed[path] = before, after
    print(len(changed), "files", "to write" if args.write else "(preview)")
    for path, (before, after) in changed.items():
        if args.diff:
            label = str(path.relative_to(manifest.ROOT))
            print("".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True),
                                              "a/" + label, "b/" + label)), end="")
    if args.write:
        for path, (before, _) in changed.items():
            if path.read_bytes() != before.encode():
                raise SystemExit(f"source changed during review: {path}")
        for path, (_, after) in changed.items():
            path.write_bytes(after.encode())


if __name__ == "__main__":
    main()
