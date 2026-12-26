"""Plan parallel, separately compiled bootstrap units from the source tree.

This is a protocol for the fully annotated compiler, not a Python import
resolver. Unknown ABI constructs must be rejected, not silently stubbed.
The serial bootstrap remains an independent reference implementation.
"""
import ast
from concurrent.futures import ProcessPoolExecutor
from multiprocessing import get_context
from dataclasses import dataclass
import functools
import hashlib
import os
from pathlib import Path
import pickle
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import selfhost_splice as splice

import selfhost_manifest as manifest
import interfaces
import module_graph

JOBS_ABI = Path(manifest.JOBS_ABI)
DEFAULT_SHARDS = 21
UNIT_COUNT = DEFAULT_SHARDS + 1
_IDENT = re.compile(r"[A-Za-z_]\w*")
_DEF_START = re.compile(r"^def [a-zA-Z_]", re.M)

@dataclass(frozen=True)
class Unit:
    index: int                 # 0 owns the module entry, class metadata and constructors
    source: bytes
    owned: tuple[str, ...]
    imports: tuple[str, ...]  # bodyless signatures; link by name, not local ordinals
    module: str = ""


def _declarations(block, offset):
    """Parse an isolated run of whole definitions, retain only interface ASTs.

    Function bodies are copied from the original bytes. After parsing, only
    nested definitions and field declarations affect partition planning.
    """
    tree = ast.parse(block)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            keep = [s for s in node.body if isinstance(s, ast.FunctionDef)]
            for sub in keep:
                sub.body = []
            node.body = keep
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, ast.FunctionDef) and m.name != "__init__":
                    keep = [s for s in m.body if isinstance(s, ast.FunctionDef)]
                    for sub in keep:
                        sub.body = []
                    m.body = keep
    ast.increment_lineno(tree, offset)
    return tree.body


@functools.lru_cache(maxsize=1)
def _planner_fingerprint():
    h = hashlib.sha256(f"units-v2:{sys.version_info[0]}.{sys.version_info[1]}".encode())
    for p in (Path(__file__), Path(module_graph.__file__), Path(splice.__file__), Path(manifest.__file__),
              Path(splice.__file__).with_name("compiler_layout.py")):
        try:
            h.update(p.read_bytes())
        except OSError:
            h.update(b"?")
        h.update(b"\0")
    return h.hexdigest()


def _atomic_write_bytes(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tf:
        tf.write(data)
    os.replace(tf.name, path)


def _cached_block_decls(block, offset, cache_dir):
    if cache_dir is None:
        return _declarations(block, offset)
    fp = _planner_fingerprint()
    key = hashlib.sha256(f"{fp}:blk:".encode() + block.encode("utf-8", "surrogateescape")).hexdigest()
    path = cache_dir / "blocks" / f"{key}.pkl"
    try:
        nodes = pickle.loads(path.read_bytes())
        mod = ast.Module(body=nodes, type_ignores=[])
        ast.increment_lineno(mod, offset)
        return mod.body
    except (OSError, EOFError, pickle.UnpicklingError, ValueError, AttributeError):
        pass
    nodes = _declarations(block, 0)
    try:
        _atomic_write_bytes(path, pickle.dumps(nodes, protocol=pickle.HIGHEST_PROTOCOL))
    except OSError:
        pass
    ast.increment_lineno(ast.Module(body=nodes, type_ignores=[]), offset)
    return nodes


def compiler_tree(text, workers, cache_dir=None):
    """Separate at top-level declarations only. A bad cut (e.g. inside a
    multiline string) must be re-parsed unsplit, never treated as a new unit.
    """
    if cache_dir is None and (workers < 2 or os.name == "nt"):
        return ast.parse(text)
    starts = [0]
    for m in _DEF_START.finditer(text):
        if m.start() - starts[-1] >= 140_000:
            starts.append(m.start())
    blocks = [text[a:b] for a, b in zip(starts, starts[1:] + [len(text)])]
    body = []
    offset = 0
    offsets = []
    for block in blocks:
        offsets.append(offset)
        offset += block.count("\n")
    try:
        if cache_dir is not None and (workers < 2 or os.name == "nt"):
            for block, off in zip(blocks, offsets):
                body.extend(_cached_block_decls(block, off, cache_dir))
            return ast.Module(body=body, type_ignores=[])
        with ProcessPoolExecutor(min(10, workers), mp_context=get_context("fork")) as pool:
            if cache_dir is None:
                for nodes in pool.map(_declarations, blocks, offsets):
                    body.extend(nodes)
            else:
                for nodes in pool.map(_cached_block_decls, blocks, offsets, [cache_dir] * len(blocks)):
                    body.extend(nodes)
    except SyntaxError:
        return ast.parse(text)
    return ast.Module(body=body, type_ignores=[])


def _cached_mod_tree(text, cache_dir):
    if cache_dir is None:
        return ast.parse(text)
    fp = _planner_fingerprint()
    key = hashlib.sha256(f"{fp}:mod:".encode() + text.encode("utf-8", "surrogateescape")).hexdigest()
    path = cache_dir / "mods" / f"{key}.pkl"
    try:
        nodes = pickle.loads(path.read_bytes())
        return ast.Module(body=nodes, type_ignores=[])
    except (OSError, EOFError, pickle.UnpicklingError, ValueError, AttributeError):
        pass
    nodes = _declarations(text, 0)
    try:
        _atomic_write_bytes(path, pickle.dumps(nodes, protocol=pickle.HIGHEST_PROTOCOL))
    except OSError:
        pass
    return ast.Module(body=nodes, type_ignores=[])


def _cached_module_parse(group, source, parsed, cache_dir):
    if cache_dir is None:
        return module_graph.parse(group, source, parsed)
    fp = _planner_fingerprint()
    key = hashlib.sha256(f"{fp}:mg:{group}:".encode() + source.encode("utf-8", "surrogateescape")).hexdigest()
    path = cache_dir / "mg" / f"{key}.pkl"
    try:
        exports, reads, writes, loads, calls = pickle.loads(path.read_bytes())
        scan = module_graph.InitScan()
        scan.loads = loads
        scan.calls = calls
        return module_graph.Module(group, parsed, source.splitlines(keepends=True), exports, reads, writes, scan)
    except (OSError, EOFError, pickle.UnpicklingError, ValueError, TypeError, AttributeError):
        pass
    mod = module_graph.parse(group, source, parsed)
    try:
        _atomic_write_bytes(
            path,
            pickle.dumps((mod.exports, mod.references, mod.writes, mod.eager.loads, mod.eager.calls),
                         protocol=pickle.HIGHEST_PROTOCOL),
        )
    except OSError:
        pass
    return mod


def sources(workers, cache_dir=None):
    """Bind frontend aliases, then project independent modules onto the seed ABI."""
    spec = splice.LAYERS["L5_full"]
    layer_files = {f for k in spec["modules"] for f in splice.module_files(splice.MODULES[k])}
    rename_cache = splice.RenameCache(str(cache_dir / "splice")) if cache_dir is not None else None
    core = []
    modules = []
    for key in spec["modules"]:
        meta = splice.MODULES[key]
        if key == "compiler":
            for group, source in module_graph.inputs():
                parsed = compiler_tree(source, workers, cache_dir=cache_dir)
                core.append(_cached_module_parse(group, source, parsed, cache_dir))
            # Reserve the public linker spellings before renaming the frontend.
            modules.append(dict(key=key, tag=meta["tag"], imports={},
                                tops={s: info for unit in core for s, info in unit.exports.items()},
                                identifiers=set().union(*(unit.references for unit in core))))
            continue
        prep = rename_cache.load_prep(meta, "drop", layer_files) if rename_cache is not None else None
        if prep is not None:
            text = prep["text"]
            imports = prep["imports"]
            tops = prep["tops"]
            identifiers = prep["identifiers"]
            tree = None
            lines = text.splitlines(keepends=True)
        else:
            snap = {} if rename_cache is not None else None
            text, orig_lines, trim_info = splice.module_source(meta, "drop", snap)
            text, strip_info, imports = splice.strip_layer_imports(text, layer_files)
            tree = _cached_mod_tree(text, cache_dir)
            tops = splice.collect_tops(tree)
            identifiers = set(_IDENT.findall(text))
            lines = text.splitlines(keepends=True)
            if rename_cache is not None:
                rename_cache.store_prep(
                    meta, "drop", layer_files,
                    dict(text=text, orig_lines=orig_lines, trim=trim_info,
                         stripped_imports=strip_info, imports=imports, tops=tops,
                         identifiers=identifiers), snap=snap)
        modules.append(dict(key=key, tag=meta["tag"], tree=tree, lines=lines, text=text,
                            tops=tops, imports=imports, identifiers=identifiers))
    # The frontend has explicit imports but still needs collision-free names
    # for the seed. Resolve by namespace priority, not input discovery order.
    priority = {key: i for i, key in enumerate(("lexer", "parser", "desugar", "typecheck", "compiler"))}
    modules.sort(key=lambda m: (priority.get(m["key"], -1), m["key"]))
    splice.allocate_names(modules, splice.driver_reserved_names(spec["driver"]))
    splice.check_bare_deps(modules, "L5_full")
    by_key = {m["key"]: m for m in modules}
    for mod in modules:
        if mod["key"] == "compiler":
            if any(k != v for k, v in mod["local_map"].items()):
                raise ValueError("compiler symbol conflicts with bootstrap driver")
            external = {key: {n for n, alias in item["local_map"].items() if n == alias}
                        for key, item in by_key.items() if key != "compiler"}
            external["runtime"] = interfaces.RUNTIME
            for unit in module_graph.resolve(core, interfaces.IMPORTS, external):
                yield unit.name, unit.tree, unit.lines
            continue
        visible = splice.effective_visible(mod, by_key)
        if any(k != v for k, v in visible.items()):
            if splice.MODULES[mod["key"]].get("dedupe_shadowed"):
                raise ValueError("unexpected rename in the final compiler layer")
            cached = rename_cache.load(mod["text"], visible) if rename_cache is not None else None
            if cached is not None:
                text = cached["text2"]
            else:
                if cache_dir is not None or mod["tree"] is None:
                    rename_tree = ast.parse(mod["text"])
                else:
                    rename_tree = mod["tree"]
                renamer = splice.ModuleRenamer(mod["text"], visible)
                text = renamer.run(rename_tree)
                if rename_cache is not None:
                    val = splice.validate_rename(mod["text"], text, visible, "units/" + mod["key"])
                    if not (val["ast_ok"] and val["token_ok"]):
                        raise splice.SpliceError("rename validation failed: " + val["detail"])
                    rename_cache.store(mod["text"], visible, text, len(renamer.edits), val)
            yield mod["key"], _cached_mod_tree(text, cache_dir), text.splitlines(keepends=True)
        else:
            if mod["tree"] is None:
                mod["tree"] = _cached_mod_tree(mod["text"], cache_dir)
            yield mod["key"], mod["tree"], mod["lines"]
    driver = splice.resolve_driver_text(spec["driver"], by_key)
    yield "pc", _cached_mod_tree(driver, cache_dir), driver.splitlines(keepends=True)


def freeze_fields(cls):
    """Implicit fields depend on writes *outside* the class in the canonical ABI.

    Turn constructor declarations into explicit slots in every unit. Without
    this, omitting a function can change the offset of an unrelated field.
    """
    known = {x.target.id for x in cls.body if isinstance(x, ast.AnnAssign)}
    fields = {}
    for ctor in cls.body:
        if not isinstance(ctor, ast.FunctionDef) or ctor.name != "__init__":
            continue
        params = {p.arg: p.annotation for p in ctor.args.args}
        for stmt in ctor.body:
            if isinstance(stmt, ast.AnnAssign):
                target = stmt.target
            elif isinstance(stmt, ast.Assign) and len(stmt.targets) == 1:
                target = stmt.targets[0]
            else:
                continue
            if not (isinstance(target, ast.Attribute) and isinstance(target.value, ast.Name)
                    and target.value.id == "self" and target.attr not in known):
                continue
            if isinstance(stmt, ast.AnnAssign):
                ty = ast.unparse(stmt.annotation)
            elif isinstance(stmt.value, ast.Constant) and type(stmt.value.value) in (int, bool, float, str):
                ty = type(stmt.value.value).__name__
            elif isinstance(stmt.value, ast.Name) and params.get(stmt.value.id):
                ty = ast.unparse(params[stmt.value.id])
            else:
                raise ValueError(f"explicit field type required: {cls.name}.{target.attr}")
            if fields.setdefault(target.attr, ty) != ty:
                raise ValueError(f"ambiguous field {cls.name}.{target.attr}")
    return "".join(f"    {name}: {ty}\n" for name, ty in fields.items())


def signature(lines, fn):
    if (fn.decorator_list or not fn.returns or fn.args.vararg or fn.args.kwarg or
            any(not p.annotation and p.arg != "self" for p in fn.args.args)):
        raise ValueError(f"unsupported bootstrap signature: {fn.name}")
    last = fn.returns.end_lineno - 1
    header = "".join(lines[fn.lineno-1:last]) + lines[last].encode()[:fn.returns.end_col_offset].decode()
    return header + ":\n" + " " * (fn.col_offset + 4) + "pass\n"


def shared_interface(lines, start, end, slots):
    chunks = []
    for pos in range(start, end):
        if pos in slots:
            chunks.append((None, "".join(lines[start:pos])))
            chunks.append((slots[pos], lines[pos]))
            start = pos+1
    chunks.append((None, "".join(lines[start:end])))
    return chunks


def module_shards(names, count):
    """Allocate a stable object range for each layer, even when bodies grow."""
    weights = {"asm": 3, "lower": 9, "opt": 2}
    keys = sorted(names)
    if count < len(keys):  # Explicit small plans may co-locate modules.
        return {key: [1 + i % count] for i, key in enumerate(keys)}
    slots = {key: [i] for i, key in enumerate(keys, 1)}
    for i in range(len(keys) + 1, count + 1):
        key = max(keys, key=lambda k: weights.get(k, 1) / len(slots[k]))
        slots[key].append(i)
    return slots


def plan(count, workers=10, cache_dir=None):
    if not 2 <= count <= 96:
        raise ValueError("bootstrap unit count must be in [2, 96]")
    # Partition within each module, never by discovery order. Unit zero owns
    # the shared class layout, constructors and global initialization.
    records = []
    symbols = set()
    children = {}
    providers = {}
    digest = hashlib.sha256()
    src_iter = sources(workers) if cache_dir is None else sources(workers, cache_dir=cache_dir)
    for module, tree, lines in src_iter:
        digest.update(manifest.native_source("".join(lines)).encode())
        cursor = 0
        interface = lines.copy()
        slots_by_line = {}
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                lines[node.lineno-1] += freeze_fields(node)
                interface[node.lineno-1] = lines[node.lineno-1]
                functions = [f for f in node.body if isinstance(f, ast.FunctionDef)]
                owner = node.name
            elif isinstance(node, ast.FunctionDef):
                functions, owner = [node], ""
            else:
                # Module effects belong only to unit zero. Workers require typed
                # global slots, not their often very large initializer bodies.
                if isinstance(node, (ast.AnnAssign, ast.AugAssign, ast.Expr, ast.For)):
                    start, end = node.lineno - 1, node.end_lineno
                    declaration = ""
                    if isinstance(node, ast.AnnAssign):
                        if not isinstance(node.target, ast.Name):
                            raise ValueError("bootstrap globals require simple names")
                        declaration = f"{node.target.id}: {ast.unparse(node.annotation)}\n"
                        slots_by_line[start] = node.target.id
                    interface[start:end] = [declaration] + [""] * (end-start-1)
                continue
            for fn in functions:
                name = f"{owner}_{fn.name}" if owner else fn.name
                if name in symbols or not name.isascii():
                    raise ValueError(f"ambiguous bootstrap symbol {name}")
                symbols.add(name)
                providers[name] = module
                start = fn.lineno - 1
                shared = ("".join(lines[cursor:start]),
                          shared_interface(interface, cursor, start, slots_by_line))
                body = "".join(lines[start:fn.end_lineno])
                stub = signature(lines, fn)
                records.append((shared, name, owner, fn.name, stub, body))
                children[name] = [n.name for n in fn.body if isinstance(n, ast.FunctionDef)]
                for child in children[name]:
                    if child in symbols or not child.isascii():
                        raise ValueError(f"ambiguous nested bootstrap symbol {child}")
                    symbols.add(child)
                cursor = fn.end_lineno
        shared = ("".join(lines[cursor:]), shared_interface(interface, cursor, len(lines), slots_by_line))
        records.append((shared, "", "", "", "", ""))
    shards = module_shards(set(providers.values()), count)
    owners = {}
    loads = {i: 0 for i in range(1, count + 1)}
    by_mod = {}
    for _, name, _, short, _, body in records:
        if not name or short == "__init__":
            continue
        by_mod.setdefault(providers[name], []).append((len(body), name))
    for mod in sorted(by_mod):
        choices = shards[mod]
        for bsz, name in sorted(by_mod[mod], key=lambda item: (-item[0], item[1])):
            index = min(choices, key=lambda c: (loads[c], c))
            owners[name] = index
            loads[index] += bsz
    refs = [set() for _ in range(count+1)]
    shared_chunks = []
    # A module variable needs a slot in a consumer only when referenced by
    # that unit. Type names, default values and method signatures count too.
    for shared, name, _, short, stub, body in records:
        for slot, text in shared[1]:
            if not slot and text:
                shared_chunks.append(text)
        if not name:
            continue
        if short == "__init__":
            owners[name] = 0
        index = owners[name]
        refs[index].update(_IDENT.findall(body))
        # The declaration name itself is not a dependency. Default expressions
        # on a visible signature can refer to globals, regardless of ownership.
        if "=" in stub:
            shared_chunks.append(stub.partition("(")[2])
    shared_names = set(_IDENT.findall(" ".join(shared_chunks)))
    units = []
    for index in range(count+1):
        parts, owned, imports = [], [], []
        needed = refs[index] | shared_names
        for shared, name, owner, _, stub, body in records:
            if index:
                chunks = shared[1]
                if len(chunks) == 1 and chunks[0][0] is None:
                    parts.append(chunks[0][1])
                else:
                    for slot, text in chunks:
                        if not slot or slot in needed:
                            parts.append(text)
            else:
                parts.append(shared[0])
            if not name:
                continue
            if owners[name] == index:
                parts.append(body)
                owned.append(name)
                owned.extend(children[name])
            elif not index or owner or name in needed:
                imports.append(name)
                parts.append(stub)
        labels = [key for key, indices in shards.items() if index in indices]
        label = "+".join(labels) if index else "entry"
        units.append(Unit(index, manifest.native_source("".join(parts)).encode(),
                          tuple(owned), tuple(imports), label))
    return units, digest.hexdigest()
