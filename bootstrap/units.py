"""Plan parallel, separately compiled R89 bootstrap units from the source tree.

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

JOBS_ABI = Path(manifest.JOBS_ABI)
_IDENT = re.compile(r"[A-Za-z_]\w*")
_DEF_START = re.compile(r"^def [a-zA-Z_]", re.M)

@dataclass(frozen=True)
class Unit:
    index: int                 # 0 owns the module entry, class metadata and constructors
    source: bytes
    owned: tuple[str, ...]
    imports: tuple[str, ...]  # bodyless signatures; link by name, not local ordinals


def _declarations(block, offset):
    """Parse an isolated run of whole definitions, retain only interface ASTs.

    Function bodies are copied from the original bytes. After parsing, only
    nested definitions and field declarations affect partition planning.
    """
    tree = ast.parse(block)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef):
            node.body = [s for s in node.body if isinstance(s, ast.FunctionDef)]
        elif isinstance(node, ast.ClassDef):
            for m in node.body:
                if isinstance(m, ast.FunctionDef) and m.name != "__init__":
                    m.body = [s for s in m.body if isinstance(s, ast.FunctionDef)]
    ast.increment_lineno(tree, offset)
    return tree.body


@functools.lru_cache(maxsize=1)
def _planner_fingerprint():
    h = hashlib.sha256(f"units-v1:{sys.version_info[0]}.{sys.version_info[1]}".encode())
    for p in (Path(__file__), Path(splice.__file__), Path(manifest.__file__),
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


def sources(workers, cache_dir=None):
    """Apply the established L5 binding policy before cutting function bodies.

    Splice the small frontend layers with their scope-aware renamer. The large
    compiler layer has no renamed identifiers: parse it just once, checking
    shadowed bindings directly on the AST used to plan its partitions.
    """
    spec = splice.LAYERS["L5_full"]
    layer_files = {f for k in spec["modules"] for f in splice.module_files(splice.MODULES[k])}
    rename_cache = splice.RenameCache(str(cache_dir / "splice")) if cache_dir is not None else None
    modules = []
    for key in spec["modules"]:
        meta = splice.MODULES[key]
        if meta.get("dedupe_shadowed"):
            text, _, _ = splice.module_source(dict(meta, dedupe_shadowed=False), "drop")
            tree = compiler_tree(text, workers, cache_dir=cache_dir)
            owners = [key] * (text.count("\n") + 1)
            dropped = splice.shadowed_bindings(tree, owners, key)
            lines = text.splitlines(keepends=True)
            for node, _ in dropped:
                # Only remove complete, isolated statements. Keep AST line offsets.
                if node.col_offset or lines[node.end_lineno-1].encode()[node.end_col_offset:].strip().startswith(b";"):
                    raise ValueError("shadowed definition shares a statement line")
                for i in range(splice._node_start_line(node)-1, node.end_lineno):
                    lines[i] = ""
            removed = {node for node, _ in dropped}
            tree.body = [node for node in tree.body if node not in removed]
            if any(isinstance(t, ast.ImportFrom) and f"{t.module}.py" in layer_files for t in tree.body):
                raise ValueError("unexpected intra-layer import in compiler group")
            imports = {}
            # A conservative identifier superset suffices for name reservation.
            identifiers = set(_IDENT.findall(text))
            tops = splice.collect_tops(tree)
        else:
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
    splice.allocate_names(modules, splice.driver_reserved_names(spec["driver"]))
    splice.check_bare_deps(modules, "L5_full")
    by_key = {m["key"]: m for m in modules}
    for mod in modules:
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
            yield _cached_mod_tree(text, cache_dir), text.splitlines(keepends=True)
        else:
            if mod["tree"] is None:
                mod["tree"] = _cached_mod_tree(mod["text"], cache_dir)
            yield mod["tree"], mod["lines"]
    driver = splice.resolve_driver_text(spec["driver"], by_key)
    yield _cached_mod_tree(driver, cache_dir), driver.splitlines(keepends=True)


def freeze_fields(cls):
    """Implicit fields depend on writes *outside* the class in the R89 ABI.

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


def plan(count, workers=10, cache_dir=None):
    if not 2 <= count <= 96:
        raise ValueError("bootstrap unit count must be in [2, 96]")
    # Units are independent of worker count and work-stealing order. Leave
    # dedicated slots for the few very large dispatchers. Stable hashing avoids
    # invalidating unrelated objects for ordinary function edits.
    records = []
    symbols = set()
    children = {}
    digest = hashlib.sha256()
    src_iter = sources(workers) if cache_dir is None else sources(workers, cache_dir=cache_dir)
    for tree, lines in src_iter:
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
    heavy = sorted((r for r in records if r[1] and r[3] != "__init__"),
                   key=lambda r: (-len(r[5]), r[1]))[:min(3, count // 6)]
    slots = {r[1]: i+1 for i,r in enumerate(heavy)}
    common = 1 + len(slots)
    owners = {}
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
        number = int.from_bytes(hashlib.sha256(name.encode()).digest()[:4], "little")
        index = 0 if short == "__init__" else slots.get(name, common + number % (count+1-common))
        owners[name] = index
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
        units.append(Unit(index, manifest.native_source("".join(parts)).encode(), tuple(owned), tuple(imports)))
    return units, digest.hexdigest()
