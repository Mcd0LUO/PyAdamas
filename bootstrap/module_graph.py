"""Resolve the compiler modules before projecting them onto the seed ABI.
Only module initialization requires an ordering. Recursive function references
are resolved against declarations from the entire graph, not the previous module.
"""
import ast
import builtins
from collections import Counter
from dataclasses import dataclass
import symtable

import selfhost_manifest as manifest
import selfhost_splice as splice


@dataclass
class Module:
    name: str
    tree: ast.Module
    lines: list[str]
    exports: dict
    references: set[str]
    writes: dict[str, bool]  # non-exported binding -> explicitly global
    eager: "InitScan"


def global_accesses(table, reads, writes):
    for symbol in table.get_symbols():
        if not symbol.is_global():
            continue
        if symbol.is_referenced():
            reads.add(symbol.get_name())
        if symbol.is_assigned() or symbol.is_imported():
            name = symbol.get_name()
            writes[name] = symbol.is_declared_global() or writes.get(name, False)
    for child in table.get_children():
        global_accesses(child, reads, writes)


class InitScan(splice._LoadScanner):
    """Only run bodies reached by calls, not functions merely declared or loaded."""

    def __init__(self):
        super().__init__()
        self.calls = {}
        self.stores = Counter()
        self.aliases = {}

    def scan(self, node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.stores.update(arg.arg for arg in ast.iter_child_nodes(node.args)
                               if isinstance(arg, ast.arg))
        for stmt in node.body:
            self.visit(stmt)
        # Only straight-line, single-name assignments can establish aliases.
        declarations = splice.top_binding_nodes(node)
        for name, stmt, kind in declarations:
            if kind == "global" and isinstance(stmt.value, ast.Name) and self.stores[name] == 1:
                self.aliases[name] = stmt.value.id
        return declarations

    def visit_Name(self, node):
        if isinstance(node.ctx, (ast.Store, ast.Del)):
            self.stores[node.id] += 1
        super().visit_Name(node)

    def visit_ClassDef(self, node):
        self.stores[node.name] += 1
        # Class members do not rebind names in the enclosing scope.
        outer = self.stores
        self.stores = Counter()
        super().visit_ClassDef(node)
        self.stores = outer

    def visit_Match(self, node):
        for case in node.cases:
            for part in ast.walk(case.pattern):
                if isinstance(part, (ast.MatchAs, ast.MatchStar)) and part.name:
                    self.stores[part.name] += 1
                elif isinstance(part, ast.MatchMapping) and part.rest:
                    self.stores[part.rest] += 1
        self.generic_visit(node)

    def visit_alias(self, node):
        self.stores[node.asname or node.name.split(".")[0]] += 1

    def visit_ExceptHandler(self, node):
        if node.name:
            self.stores[node.name] += 1
        self.generic_visit(node)

    def record(self, target):
        if isinstance(target, ast.Name):
            key = (target.id, "")
        elif isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name):
            key = (target.value.id, target.attr)
        elif (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Call)
              and isinstance(target.value.func, ast.Name)):
            key = (target.value.func.id, target.attr)
        elif not isinstance(target, ast.Attribute):
            raise ValueError(f"indirect initializer call at line {target.lineno}: {ast.unparse(target)}")
        else:
            return
        self.calls.setdefault(key, target.lineno)

    def visit_Call(self, node):
        self.record(node.func)
        self.generic_visit(node)

    def _visit_def_header(self, node):
        self.stores[node.name] += 1
        for decorator in node.decorator_list:
            self.record(decorator)
        super()._visit_def_header(node)


def body_effects(fn, cls):
    """Resolve nested functions in lexical scope, including captured siblings."""
    effects = InitScan()
    todo = [(fn, {})]
    seen = set()
    while todo:
        node, enclosing = todo.pop()
        if node in seen:
            continue
        seen.add(node)
        scope = splice.function_scope(node)
        bindings = enclosing.copy()
        for name in scope["globals"]:
            bindings.pop(name, None)
        bindings.update(dict.fromkeys(scope["locals"]))
        scan = InitScan()
        for name, stmt, kind in scan.scan(node):
            if name not in scope["locals"] or scan.stores[name] != 1:
                continue
            if kind == "def":
                bindings[name] = (stmt, bindings)
            elif name in scan.aliases:
                # A string denotes a global; tuples carry the defining closure.
                source = scan.aliases[name]
                bindings[name] = bindings.get(source, source)
        captured = enclosing.keys() - scope["locals"] - scope["globals"]
        for name in sorted(scan.stores.keys() & captured):
            raise ValueError(f"indirect initializer writes captured binding {name} at line {node.lineno}")
        effects.loads.update(scan.loads - bindings.keys())
        for (name, method), line in scan.calls.items():
            if name not in bindings:
                effects.calls[name, method] = line
            elif method and name == "self" and cls:
                effects.calls[cls, method] = line
            elif isinstance(bindings[name], str):
                effects.calls[bindings[name], method] = line
            elif bindings[name] is not None and not method:
                todo.append(bindings[name])
            elif not method:
                raise ValueError(f"indirect initializer call at line {line}: {name}")
    return effects


def reachable_effects(provider, decl, method):
    # units._declarations removes bodies from cached/parallel trees. Recover
    # only reachable definitions and retain the original diagnostic lines.
    text = "".join(provider.lines[decl.lineno - 1:decl.end_lineno])
    node = ast.parse(text).body[0]
    ast.increment_lineno(node, decl.lineno - 1)
    if isinstance(node, ast.ClassDef):
        fn = next((m for m in node.body if isinstance(m, ast.FunctionDef)
                   and m.name == (method or "__init__")), None)
        return body_effects(fn, node.name) if fn else InitScan()
    return InitScan() if method else body_effects(node, "")


def initializer_dependencies(root, modules, owners, definitions, cache):
    # Edges belong to the caller being initialized, not to intermediate
    # providers: a provider can safely be loaded before its deferred imports.
    deps = {owners[s] for s in root.eager.loads if s in owners and owners[s] != root.name}
    seen = set()
    for call, line in sorted(root.eager.calls.items(), key=lambda item: item[1]):
        todo = [(call, root)]
        while todo:
            key, caller = todo.pop()
            name, method = key
            if not method and name in caller.writes:
                raise ValueError(f"{root.name}:{line}: indirect initializer call through {name}")
            if key in seen:
                continue
            seen.add(key)
            if name not in owners:
                continue
            provider = modules[owners[name]]
            scan = provider.eager
            if name in scan.aliases:
                todo.append(((scan.aliases[name], method), provider))
                continue
            if not method and (name not in definitions or scan.stores[name] > 1):
                raise ValueError(f"{root.name}:{line}: indirect initializer call through {name}")
            if name not in definitions:
                continue
            if key not in cache:
                try:
                    cache[key] = reachable_effects(provider, definitions[name], method)
                except ValueError as exc:
                    raise ValueError(f"{root.name}:{line}: in {provider.name}.{name}: {exc}") from exc
            effects = cache[key]
            todo.extend((target, provider) for target in effects.calls)
            for symbol in effects.loads:
                if symbol not in owners:
                    continue
                if owners[symbol] != root.name:
                    deps.add(owners[symbol])
                elif root.exports[symbol]["line"] >= line:
                    raise ValueError(f"compiler initializer cycle: {root.name}.{symbol} before definition")
    return deps


def parse(name, text, tree):
    lines = text.splitlines(keepends=True)
    bindings = set()
    for symbol, _, _ in splice.top_binding_nodes(tree):
        if symbol in bindings:
            raise ValueError(f"{name}: duplicate declaration {symbol}")
        bindings.add(symbol)
    exports = splice.collect_tops(tree)
    table = symtable.symtable(text, name, "exec")
    local = {s.get_name() for s in table.get_symbols() if s.is_assigned() or s.is_imported()}
    reads, writes = set(), {}
    global_accesses(table, reads, writes)
    scan = InitScan()
    # A nested global write invalidates an otherwise single-assignment alias.
    scan.stores.update(s for s, explicit in writes.items() if explicit)
    declarations = scan.scan(tree)
    for symbol, stmt, _ in declarations:
        source = scan.aliases.get(symbol)
        if source in exports and exports[source]["line"] > stmt.lineno:
            del scan.aliases[symbol]
    # A function cannot manufacture an undeclared global in the shared namespace.
    # Keep ordinary top-level loop variables/imports for conflict checks only.
    writes = {s: explicit for s, explicit in writes.items() if s not in exports}
    # u64 is a built-in fixed-width scalar type (local annotations show up in symtable globals), not a module export.
    reads -= local | {"__conditional_annotations__", "u64"}
    return Module(name, tree, lines, exports, reads, writes, scan)


def inputs():
    meta = splice.MODULES["compiler"]
    for group in manifest.COMPILER_GROUPS:
        if group in ("parser", "desugar"):
            continue
        part = dict(meta, files=manifest.group_files(group), dedupe_shadowed=False)
        yield group, splice.module_source(part, "drop")[0]


def resolve(modules, contracts, external):
    by_name = {}
    owners = {}
    for mod in modules:
        if mod.name in by_name:
            raise ValueError(f"duplicate compiler module {mod.name}")
        by_name[mod.name] = mod
        for symbol in mod.exports:
            if symbol in owners:
                raise ValueError(f"ambiguous export {symbol}: {owners[symbol]}, {mod.name}")
            owners[symbol] = mod.name
    if set(by_name) != set(contracts):
        raise ValueError(f"unexpected or missing modules: {sorted(set(by_name) ^ set(contracts))}")
    pending = {}
    definitions = {node.name: node for mod in by_name.values() for node in mod.tree.body
                   if isinstance(node, (ast.FunctionDef, ast.ClassDef))}
    cache = {}
    for name, mod in by_name.items():
        imports = {}
        for provider, symbols in contracts[name].items():
            for symbol in symbols.split():
                if symbol in imports or symbol in mod.exports:
                    raise ValueError(f"{name}: conflicting import {symbol}")
                if provider in by_name:
                    if owners.get(symbol) != provider:
                        raise ValueError(f"{name}: missing export {provider}.{symbol}")
                elif symbol not in external.get(provider, ()):
                    raise ValueError(f"{name}: missing external {provider}.{symbol}")
                imports[symbol] = provider
        for symbol in sorted(mod.writes):
            if symbol in owners or symbol in imports:
                origin = owners.get(symbol, imports.get(symbol))
                raise ValueError(f"{name}: cross-module global write {origin}.{symbol}")
            if mod.writes[symbol]:
                raise ValueError(f"{name}: undeclared global write {symbol}")
        for symbol in sorted(mod.references):
            if symbol not in imports and (symbol in owners or not hasattr(builtins, symbol)):
                origin = owners.get(symbol, "external")
                raise ValueError(f"{name}: undeclared import {origin}.{symbol}")
        pending[name] = initializer_dependencies(mod, by_name, owners, definitions, cache)
    # contracts supplies a stable ABI layout tiebreaker, not binding precedence.
    order = []
    while pending:
        ready = next((n for n in contracts if n in pending and not pending[n]), None)
        if ready is None:
            raise ValueError(f"compiler initializer cycle: {pending}")
        order.append(by_name[ready])
        del pending[ready]
        for remaining in pending.values():
            remaining.discard(ready)
    return order
