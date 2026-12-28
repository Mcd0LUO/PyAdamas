#!/usr/bin/env python3
"""tools/selfhost_splice.py -- stage1 frontend splice harness (lexer/parser/desugar -> single-file L0..L5).

Subcommands:
  gen      generate L0/L1/L2/L3/L4/L5 single files + per-layer drivers + rename/validation manifest
           (does not invoke the reference compiler).
           Opt-in acceleration: --l5-only plans only L5; with PYADAMAS_TRAIN_SPLICE_CACHE=DIR,
           reuse rename outputs and AST/token validation results keyed by "input text + visible
           name map", and reuse preprocessing stages (module_source/dedupe/strip_imports/tops/
           identifiers) keyed by "source content sha + layer file set". Final L5 splice global
           checks (AST parse / top-level duplicates / driver placeholders / validations_ok) always
           run; by default (variable unset) the original path is used unchanged.
  l5base   L5 baseline regression: build only the L5 layer, reference compiler builds L5 ->
           tests/run tokens/ast/check 100% (--canonical also checks asm_cases IR/asm byte-for-byte,
           --check-diff also checks the reject corpus); faster than full stage1, for L5 daily
           regression / pre-merge gate.
  stage1   layered stage1 acceptance (implementation behind tools/selfhost_stage1_frontend.sh):
           a) reference compiler builds L0..L3 baseline, tests/run full-corpus tokens/ast diff;
           b) pa_compiler canonical layer-by-layer attempts, recording accept / first error;
           c) accepted layers automatically assemble/link their output and run the full-corpus
              diff for that layer's driver mode;
           d) emit JSON + markdown report (includes gap-list handoff).

Design (see historical design notes):
  * Never modify selfhost/*.py: splice/rename/derived drivers are all generated under the work dir.
  * Deterministic renaming: assign top-level names in reverse splice order (dependents claim names
    first: desugar -> parser -> lexer); conflicting names are renamed via <name>_<tag> /
    <Tag><Name> rules; each layer allocates independently, drivers resolve @module.name@
    placeholders to that layer's final name.
  * 4 top-level duplicates: Lexer/read_source/utf8_char are renamed; main is removed by trimming
    the entry tail (--mains keep switches to renaming, to validate the renamer itself).
  * Every rename is double-checked with AST + token: reverse-transforming the renamed AST must
    match the original AST; token sequence must be identical except renamed NAMEs.
  * Correctness first: reference baseline must be 100% (L0 tokens / L2 ast / L3 tokens+ast;
    L1 is the raw ast layer, the 53 desugar-scope differences are expected).
  * L5 is the whole self-hosted compiler (frontend L4 + three lower parts + four asm parts +
    pa_compiler driver); the compiler segment is one splice unit (segments reference bare names),
    baseline = after the reference compiler builds L5, canonical matches the reference compiler's
    `ir -O0`/`asm -O0` byte-for-byte (tests/compiler/asm_cases).
  * L5 is only a serial reference. Production objects resolve via the import contract in
    bootstrap/interfaces.py; each group's shared declarations have a single provider and no longer
    rely on same-name overriding.
"""
import argparse
import ast
import gc
import collections
import concurrent.futures
import copy
import glob
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import tokenize

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from compiler_layout import source_path as layout_path


def source_path(name):
    # Standalone tooling can supply a flat, private snapshot instead of src/.
    if SELFHOST != os.path.join(ROOT, "src"):
        return os.path.join(SELFHOST, name)
    return layout_path(name, SELFHOST)


SELFHOST = os.path.join(ROOT, "src")
TOOLS = os.path.join(ROOT, "tools")
CORPUS_DIR = os.path.join(ROOT, "tests", "run")
NL = chr(10)
Q = chr(34)

# Opt-in incremental splice cache (disabled by default; see RenameCache).
TRAIN_CACHE_ENV = "PYADAMAS_TRAIN_SPLICE_CACHE"
TRAIN_CACHE_SCHEMA = "train-splice-rename/1"

# Single source of truth for splice order (explicit file list, no globs).
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)
import selfhost_manifest  # noqa: E402


class SpliceError(Exception):
    pass



def read_text(path):
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        return f.read()


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def sha16(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()[:16]


def sha256_text(text):
    return hashlib.sha256(text.encode("utf-8", "surrogateescape")).hexdigest()


def script_fingerprint():
    """Splicer implementation fingerprint: this script + manifest (criteria/rename changes invalidate all)."""
    h = hashlib.sha256()
    for p in (os.path.abspath(__file__), os.path.join(TOOLS, "selfhost_manifest.py"), os.path.join(TOOLS, "compiler_layout.py")):
        try:
            with open(p, "rb") as f:
                h.update(f.read())
        except OSError:
            h.update(b"?")
        h.update(b"\0")
    return h.hexdigest()


class RenameCache:
    """Reuse rename outputs and AST/token validation results keyed by "input text + visible name map".

    opt-in: enabled only when env var PYADAMAS_TRAIN_SPLICE_CACHE points to a directory; no reads
    or writes by default. Key = schema + splicer/interpreter fingerprint + input text sha256 +
    ordered visible name map; on hit, text2 sha256 and validation verdicts are still checked.
    Final L5 splice checks (AST parse / top-level duplicates / driver placeholders /
    validations_ok) always run; the cache only reuses the deterministic and expensive rename
    stage.
    """

    def __init__(self, root):
        self.root = os.path.abspath(root)
        self.dir = os.path.join(self.root, "rename")
        self.prep_dir = os.path.join(self.root, "prep")
        self.fingerprint = script_fingerprint()
        self.pyver = sys.version.split()[0]
        self.hits = 0
        self.misses = 0
        self.writes = 0
        self.prep_hits = 0
        self.prep_misses = 0
        self.prep_writes = 0
        self.errors = 0

    @classmethod
    def from_env(cls):
        root = (os.environ.get(TRAIN_CACHE_ENV) or "").strip()
        if not root:
            return None
        try:
            cache = cls(root)
            os.makedirs(cache.dir, exist_ok=True)
            os.makedirs(cache.prep_dir, exist_ok=True)
            return cache
        except OSError as e:
            sys.stderr.write("splice: WARN: 增量缓存不可用（" + TRAIN_CACHE_ENV + "=" +
                             root + "）：" + str(e) + NL)
            return None

    def stats(self):
        return dict(dir=self.root, hits=self.hits, misses=self.misses,
                    writes=self.writes, prep_hits=self.prep_hits,
                    prep_misses=self.prep_misses, prep_writes=self.prep_writes,
                    errors=self.errors)

    def _key(self, text, visible):
        h = hashlib.sha256()
        h.update((TRAIN_CACHE_SCHEMA + "\0").encode("utf-8"))
        h.update((self.fingerprint + "\0").encode("ascii"))
        h.update(("py=" + self.pyver + "\0").encode("utf-8"))
        h.update(hashlib.sha256(
            text.encode("utf-8", "surrogateescape")).digest())
        for old, new in visible.items():
            h.update(b"\0")
            h.update(old.encode("utf-8", "surrogateescape"))
            h.update(b"=")
            h.update(new.encode("utf-8", "surrogateescape"))
        return h.hexdigest()

    def load(self, text, visible):
        key = self._key(text, visible)
        jp = os.path.join(self.dir, key + ".json")
        tp = os.path.join(self.dir, key + ".py")
        try:
            with open(jp, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                return None
            if (doc.get("schema") != TRAIN_CACHE_SCHEMA or doc.get("key") != key or
                    doc.get("fingerprint") != self.fingerprint or
                    doc.get("py") != self.pyver):
                return None
            val = doc.get("validation") or {}
            if not (val.get("ast_ok") and val.get("token_ok")):
                return None
            with open(tp, "r", encoding="utf-8", errors="surrogateescape") as f:
                text2 = f.read()
            if sha256_text(text2) != doc.get("text2_sha256"):
                return None
            self.hits += 1
            return dict(text2=text2, edits=int(doc.get("edits") or 0), validation=val)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def store(self, text, visible, text2, edits, validation):
        if not (validation.get("ast_ok") and validation.get("token_ok")):
            self.errors += 1
            return
        key = self._key(text, visible)
        jp = os.path.join(self.dir, key + ".json")
        tp = os.path.join(self.dir, key + ".py")
        try:
            os.makedirs(self.dir, exist_ok=True)
            tmp_t = tp + ".tmp." + str(os.getpid())
            write_text(tmp_t, text2)
            os.replace(tmp_t, tp)
            doc = dict(schema=TRAIN_CACHE_SCHEMA, key=key,
                       fingerprint=self.fingerprint, py=self.pyver,
                       text_sha256=sha256_text(text),
                       text2_sha256=sha256_text(text2),
                       edits=edits, validation=validation)
            tmp_j = jp + ".tmp." + str(os.getpid())
            write_text(tmp_j, json.dumps(doc, ensure_ascii=False) + NL)
            os.replace(tmp_j, jp)
            self.writes += 1
        except OSError:
            self.errors += 1

    # Preprocessing cache keyed by source SHA-256, layer files, mains, and splicer digest; full validations still run in plan_layer.

    def _prep_key(self, meta, mains, layer_files):
        # Load keys from disk; store uses the bytes already read (store_prep(snap=...)) to avoid mid-build skew.
        snap = {}
        for f in module_files(meta):
            try:
                with open(source_path(f), "rb") as fh:
                    data = fh.read()
            except OSError:
                return None
            snap[f] = hashlib.sha256(data).hexdigest()
        return self._key_from_snap(meta, mains, layer_files, snap)

    def _key_from_snap(self, meta, mains, layer_files, snap):
        files = module_files(meta)
        h = hashlib.sha256()
        h.update(("prep/" + TRAIN_CACHE_SCHEMA + "\0").encode("utf-8"))
        h.update((self.fingerprint + "\0").encode("ascii"))
        h.update(("py=" + self.pyver + "\0").encode("utf-8"))
        h.update(("mains=" + mains + "\0").encode("utf-8"))
        for f in files:
            sha = snap.get(f)
            if sha is None:
                return None
            h.update(f.encode("utf-8", "surrogateescape"))
            h.update(b"\0")
            h.update(bytes.fromhex(sha))
        for f in sorted(layer_files):
            h.update(b"L\0")
            h.update(f.encode("utf-8", "surrogateescape"))
        return h.hexdigest()

    def load_prep(self, meta, mains, layer_files):
        key = self._prep_key(meta, mains, layer_files)
        if key is None:
            return None
        jp = os.path.join(self.prep_dir, key + ".json")
        tp = os.path.join(self.prep_dir, key + ".py")
        try:
            with open(jp, "r", encoding="utf-8") as f:
                doc = json.load(f)
            if not isinstance(doc, dict):
                return None
            if (doc.get("schema") != TRAIN_CACHE_SCHEMA or doc.get("key") != key or
                    doc.get("fingerprint") != self.fingerprint or
                    doc.get("py") != self.pyver or doc.get("mains") != mains):
                return None
            with open(tp, "r", encoding="utf-8", errors="surrogateescape") as f:
                text = f.read()
            if sha256_text(text) != doc.get("text_sha256"):
                return None
            imports = collections.OrderedDict()
            for local, pair in doc.get("imports") or []:
                imports[local] = (pair[0], pair[1])
            tops = collections.OrderedDict()
            for name, info in doc.get("tops") or []:
                tops[name] = dict(kind=info["kind"], line=int(info["line"]))
            self.prep_hits += 1
            return dict(text=text, orig_lines=int(doc.get("orig_lines") or 0),
                        trim=doc.get("trim"),
                        stripped_imports=doc.get("stripped_imports") or [],
                        imports=imports, tops=tops,
                        identifiers=set(doc.get("identifiers") or []))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def store_prep(self, meta, mains, layer_files, prep, snap=None):
        if snap is None:
            key = self._prep_key(meta, mains, layer_files)
        else:
            key = self._key_from_snap(meta, mains, layer_files, snap)
        if key is None:
            return
        jp = os.path.join(self.prep_dir, key + ".json")
        tp = os.path.join(self.prep_dir, key + ".py")
        try:
            os.makedirs(self.prep_dir, exist_ok=True)
            tmp_t = tp + ".tmp." + str(os.getpid())
            write_text(tmp_t, prep["text"])
            os.replace(tmp_t, tp)
            doc = dict(schema=TRAIN_CACHE_SCHEMA, key=key,
                       fingerprint=self.fingerprint, py=self.pyver, mains=mains,
                       text_sha256=sha256_text(prep["text"]),
                       orig_lines=prep["orig_lines"], trim=prep["trim"],
                       stripped_imports=prep["stripped_imports"],
                       imports=[[k, list(v)] for k, v in prep["imports"].items()],
                       tops=[[k, v] for k, v in prep["tops"].items()],
                       identifiers=sorted(prep["identifiers"]))
            tmp_j = jp + ".tmp." + str(os.getpid())
            write_text(tmp_j, json.dumps(doc, ensure_ascii=False) + NL)
            os.replace(tmp_j, jp)
            self.prep_writes += 1
        except OSError:
            self.errors += 1


def run_bytes(cmd, timeout=300, cwd=None, env=None):
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout, cwd=cwd, env=env)
        return p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        return 124, b"", b"timeout"
    except FileNotFoundError as e:
        return 127, b"", str(e).encode("utf-8", "replace")


def dec(data):
    return data.decode("utf-8", "replace")


def first_err(stderr, prefix=""):
    for ln in dec(stderr).split(NL):
        s = ln.strip()
        if not s or s.startswith("stats "):
            continue
        if prefix and s.startswith(prefix):
            s = s[len(prefix):]
        return s
    return ""


def ensure_nl(text):
    if text and not text.endswith(NL):
        return text + NL
    return text


def say(text=""):
    print(text)


def iso_now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")



MODULES = collections.OrderedDict([
    ("lexer", dict(files=selfhost_manifest.group_files("number") + selfhost_manifest.group_files("lexer"),
                   trim_entry_file="lexer.py", tag="tok",
                   desc="独立词法模块（read_source / utf8_char / Lexer）")),
    ("parser", dict(files=selfhost_manifest.group_files("number") + selfhost_manifest.group_files("shared") +
                          selfhost_manifest.group_files("parser"), tag="psr",
                    cut_main=["parser_main.py"],
                    desc="语法模块（内置 Tok/Lexer + parser + ast dump；R43 三段拼接）")),
    ("desugar", dict(files=selfhost_manifest.group_files("desugar"), tag="dsg",
                     desc="脱糖遍（from parser import 8 个名字；R43 两段拼接）")),
    ("typecheck", dict(files=selfhost_manifest.group_files("typecheck"), tag="chk",
                       cut_main=["tc_main.py"],
                       desc="类型检查（from parser import 6 个名字；输入裸 AST；R43 五段拼接）")),
    # Whole-file reference path only. Production parses each compiler module
    # independently in bootstrap/units.py and validates its declared imports.
    ("compiler", dict(file="compiler",
                      files=(selfhost_manifest.group_files("facts") +
                             selfhost_manifest.group_files("asm") +
                             selfhost_manifest.group_files("lower") +
                             selfhost_manifest.group_files("ir") +
                             selfhost_manifest.group_files("opt") +
                             selfhost_manifest.group_files("arm") +
                             selfhost_manifest.group_files("pc")),
                      # Trim entry main from asm_main.py when present; cut_tail_main is a no-op otherwise.
                      cut_main=["asm.py", "asm_main.py"],
                      # Concatenate the pc shard tail before trimming def main across the shard boundary.
                      cut_main_join=["pa_compiler.py"],
                      tag="cmp",
                      desc="L5 serial reference projection of the compiler modules")),
])

MODULE_BY_FILE = collections.OrderedDict()
for _mk, _meta in MODULES.items():
    for _mf in (_meta["files"] if "files" in _meta else [_meta["file"]]):
        MODULE_BY_FILE[_mf] = _mk


DRIVERS = collections.OrderedDict([
    ("tokens", dict(
        modes=[("tokens", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(args[1]))",
            "    lx.run()",
            "    sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("ast_raw", dict(
        modes=[("ast_raw", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[1]))",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("ast", dict(
        modes=[("ast", [])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 2:",
            "        return 2",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[1]))",
            "    @desugar.desugar_module@(mod)",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("dual", dict(
        modes=[("tokens", ["tokens"]), ("ast", ["ast"])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 3:",
            "        return 2",
            "    if args[1] == " + Q + "tokens" + Q + ":",
            "        lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(args[2]))",
            "        lx.run()",
            "        sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "        return 0",
            "    mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(args[2]))",
            "    @desugar.desugar_module@(mod)",
            "    @parser.dump_module@(mod)",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("check", dict(
        # L4 parses and type-checks raw ASTs; keep tokens mode so lexer classes remain referenced.
        modes=[("tokens", ["tokens"]), ("check", ["check"])],
        lines=[
            "",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    if len(args) < 3:",
            "        return 2",
            "    if args[1] == " + Q + "tokens" + Q + ":",
            "        lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(args[2]))",
            "        lx.run()",
            "        sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "        return 0",
            "    path: str = args[2]",
            "    f = open(path, 'r')",
            "    src: str = f.read()",
            "    f.close()",
            "    src = @typecheck.normalize_src@(src)",
            "    toks: list[@parser.Tok@] = []",
            "    parser: @parser.Parser@ = @parser.Parser@(toks)",
            "    mod: @parser.Node@ = @parser.Node@()",
            "    try:",
            "        toks = @parser.Lexer@(src).run()",
            "        parser = @parser.Parser@(toks)",
            "        mod = parser.parse()",
            "    except ValueError as e2:",
            "        eline: int = 1",
            "        if parser.err_line > 0:",
            "            eline = parser.err_line",
            "        sys.stdout.write(" + Q + "check: error line=" + Q + " + str(eline) + chr(10))",
            "        return 1",
            "    ck: @typecheck.Checker@ = @typecheck.Checker@(path)",
            "    try:",
            "        ck.check_module(mod)",
            "    except ValueError as e3:",
            "        if ck.err_seen == 0:",
            "            sys.stdout.write(" + Q + "check: error line=1" + Q + " + chr(10))",
            "            return 1",
            "    if ck.err_seen == 1:",
            "        sys.stdout.write(" + Q + "check: error line=" + Q + " + str(ck.err_line) + chr(10))",
            "        return 1",
            "    sys.stdout.write(" + Q + "check: ok" + Q + " + chr(10))",
            "    return 0",
            "sys.exit(main())",
        ])),
    ("full", dict(
        # L5 driver supports probe modes (tokens/ast/check_probe/ir/canonical/native) and CLI fallback; check_probe preserves probe semantics separately from CLI check.
        modes=[("tokens", ["tokens"]), ("ast", ["ast"]), ("check_probe", ["check_probe"])],
        lines=[
            "",
            "# L5 生产 driver：--opt-level=1|2 / --opt-report / --opt-strict / --opt=<链> 写入本次显式 OptOptions；",
            "# --emit-level=o2 当前 fail-closed（rc=3），未知参数一律 rc=2（不静默吞）。",
            "def scan_emit_flags(args: list[str], start: int, opt: @compiler.OptOptions@) -> int:",
            "    i: int = start",
            "    while i < len(args):",
            "        a: str = args[i]",
            "        if a == " + Q + "--emit-level=o0" + Q + ":",
            "            pass",
            "        elif a == " + Q + "--emit-level=o2" + Q + ":",
            "            sys.stderr.write(" + Q + "pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see historical design notes §4 B1)" + Q + " + chr(10))",
            "            return 3",
            "        elif len(a) > 13 and a[0:13] == " + Q + "--emit-level=" + Q + ":",
            "            sys.stderr.write(" + Q + "unknown option: " + Q + " + a + chr(10))",
            "            return 2",
            "        elif @compiler.opt_cli_parse@(a, opt) == 1:",
            "            pass",
            "        else:",
            "            sys.stderr.write(" + Q + "unknown option: " + Q + " + a + chr(10))",
            "            return 2",
            "        i += 1",
            "    return 0",
            "def main() -> int:",
            "    args: list[str] = sys.argv",
            "    # 用户 CLI（build/run/asm/check/deps/--help）先行；>=0 = 已处理，",
            "    # -1 = 不是 CLI 子命令 -> 落到探针/legacy 模式。",
            "    crc: int = @compiler.cli_main@(args)",
            "    if crc >= 0:",
            "        return crc",
            "    if len(args) < 3:",
            "        sys.stderr.write(" + Q + "usage: stage1full <tokens|ast|check_probe|ir|canonical|native|batch> <src> [out] [--opt-level=1|2] [--opt-report] [--opt-strict]" + Q + " + chr(10))",
            "        return 2",
            "    mode: str = args[1]",
            "    path: str = args[2]",
            "    if mode == " + Q + "tokens" + Q + ":",
            "        lx: @lexer.Lexer@ = @lexer.Lexer@(@lexer.read_source@(path))",
            "        lx.run()",
            "        sys.stdout.write(" + Q + Q + ".join(lx.out))",
            "        return 0",
            "    if mode == " + Q + "ast" + Q + ":",
            "        mod: @parser.Node@ = @parser.parse_source@(@parser.read_source@(path))",
            "        @desugar.desugar_module@(mod)",
            "        @parser.dump_module@(mod)",
            "        return 0",
            "    if mode == " + Q + "check_probe" + Q + ":",
            "        f = open(path, 'r')",
            "        src: str = f.read()",
            "        f.close()",
            "        src = @typecheck.normalize_src@(src)",
            "        toks: list[@parser.Tok@] = []",
            "        pr: @parser.Parser@ = @parser.Parser@(toks)",
            "        mod2: @parser.Node@ = @parser.Node@()",
            "        try:",
            "            toks = @parser.Lexer@(src).run()",
            "            pr = @parser.Parser@(toks)",
            "            mod2 = pr.parse()",
            "        except ValueError as e2:",
            "            eline: int = 1",
            "            if pr.err_line > 0:",
            "                eline = pr.err_line",
            "            sys.stdout.write(" + Q + "check: error line=" + Q + " + str(eline) + chr(10))",
            "            return 1",
            "        ck: @typecheck.Checker@ = @typecheck.Checker@(path)",
            "        try:",
            "            ck.check_module(mod2)",
            "        except ValueError as e3:",
            "            if ck.err_seen == 0:",
            "                sys.stdout.write(" + Q + "check: error line=1" + Q + " + chr(10))",
            "                return 1",
            "        if ck.err_seen == 1:",
            "            sys.stdout.write(" + Q + "check: error line=" + Q + " + str(ck.err_line) + chr(10))",
            "            return 1",
            "        sys.stdout.write(" + Q + "check: ok" + Q + " + chr(10))",
            "        return 0",
            "    if mode == " + Q + "ir" + Q + ":",
            "        if len(args) > 3:",
            "            opti: @compiler.OptOptions@ = @compiler.OptOptions@()",
            "            egi: int = scan_emit_flags(args, 3, opti)",
            "            if egi != 0:",
            "                return egi",
            "        m3: @parser.Node@ = @parser.parse_source@(@parser.read_source@(path))",
            "        sys.stdout.write(@compiler.lower_module_ir@(m3, path))",
            "        return 0",
            "    if mode == " + Q + "canonical" + Q + ":",
            "        if len(args) < 4:",
            "            return 2",
            "        optc: @compiler.OptOptions@ = @compiler.OptOptions@()",
            "        if len(args) > 4:",
            "            egc: int = scan_emit_flags(args, 4, optc)",
            "            if egc != 0:",
            "                return egc",
            "        return @compiler.compile_canonical@(path, args[3], False, optc)",
            "    if mode == " + Q + "native" + Q + ":",
            "        if len(args) < 4:",
            "            return 2",
            "        optn: @compiler.OptOptions@ = @compiler.OptOptions@()",
            "        if len(args) > 4:",
            "            egn: int = scan_emit_flags(args, 4, optn)",
            "            if egn != 0:",
            "                return egn",
            "        return @compiler.compile_file@(path, args[3], False)",
            "    if mode == " + Q + "batch" + Q + ":",
            "        # 单进程批量编译（<src> <out> 成对），摊薄进程启动/运行期初始化；",
            "        # 每个文件仍走完整 canonical 管线，逐文件产物与单文件调用逐字节一致。",
            "        if len(args) < 4:",
            "            return 2",
            "        optb: @compiler.OptOptions@ = @compiler.OptOptions@()",
            "        bi: int = 2",
            "        bidx: int = 0",
            "        bfail: int = 0",
            "        while bi + 1 < len(args):",
            "            brc: int = 0",
            "            try:",
            "                brc = @compiler.compile_canonical@(args[bi], args[bi + 1], False, optb)",
            "            except ValueError as eb:",
            "                sys.stderr.write(" + Q + "batch: idx=" + Q + " + str(bidx) + " + Q + " rc=2 " + Q + " + str(eb) + chr(10))",
            "                brc = 2",
            "            if brc != 0:",
            "                bfail += 1",
            "            bidx += 1",
            "            bi += 2",
            "        if bi < len(args):",
            "            bfail += 1",
            "        if bfail != 0:",
            "            sys.stderr.write(" + Q + "batch: failures=" + Q + " + str(bfail) + " + Q + " of " + Q + " + str(bidx) + chr(10))",
            "            return 1",
            "        return 0",
            "    srcpath: str = args[1]",
            "    outpath: str = args[2]",
            "    stats: bool = False",
            "    cmode: str = " + Q + "native" + Q,
            "    opt: @compiler.OptOptions@ = @compiler.OptOptions@()",
            "    i: int = 3",
            "    while i < len(args):",
            "        if args[i] == " + Q + "--stats" + Q + ":",
            "            stats = True",
            "        elif args[i] == " + Q + "--mode=native" + Q + ":",
            "            cmode = " + Q + "native" + Q,
            "        elif args[i] == " + Q + "--mode=canonical" + Q + ":",
            "            cmode = " + Q + "canonical" + Q,
            "        elif args[i] == " + Q + "--mode=auto" + Q + ":",
            "            cmode = " + Q + "auto" + Q,
            "        elif @compiler.opt_cli_parse@(args[i], opt) == 1:",
            "            pass",
            "        elif args[i] == " + Q + "--emit-level=o0" + Q + ":",
            "            pass",
            "        elif args[i] == " + Q + "--emit-level=o2" + Q + ":",
            "            sys.stderr.write(" + Q + "pa: --emit-level=o2 not ready (M2: pa -O2 pipeline absent; see historical design notes §4 B1)" + Q + " + chr(10))",
            "            return 3",
            "        else:",
            "            sys.stderr.write(" + Q + "unknown option: " + Q + " + args[i] + chr(10))",
            "            return 2",
            "        i += 1",
            "    try:",
            "        return @compiler.compile_dispatch@(srcpath, outpath, stats, cmode, opt)",
            "    except ValueError as e4:",
            "        sys.stderr.write(" + Q + "pa_compiler: " + Q + " + str(e4) + chr(10))",
            "        return 2",
            "sys.exit(main())",
        ])),
])

MODE_META = collections.OrderedDict([
    ("tokens", dict(ref="tokens", semantic=True,
                    note="stage0 tokens 逐字节")),
    ("ast_raw", dict(ref="ast", semantic=False,
                     note="裸 ast（无 desugar）：desugar-scope 差异为预期")),
    ("ast", dict(ref="ast", semantic=True,
                 note="stage0 ast 逐字节")),
    ("check", dict(ref="check", semantic=True,
                   note="stage0 check 规范化（rc 类别 + 首条 error 行号）逐字节")),
    ("check_probe", dict(ref="check", semantic=True,
                         note="L5 驱动 check 探针（R72 改名；check_match 口径同上）")),
])

L5_PROBE_MODES = ("tokens", "ast", "check_probe")

LAYERS = collections.OrderedDict([
    ("L0_lexer", dict(modules=["lexer"], driver="tokens",
                      desc="lexer + tokens driver")),
    ("L1_parser", dict(modules=["parser"], driver="ast_raw",
                       desc="裸 parser + raw ast driver（无 desugar）")),
    ("L2_frontend", dict(modules=["parser", "desugar"], driver="ast",
                         desc="parser+desugar + ast driver")),
    ("L3_full", dict(modules=["lexer", "parser", "desugar"], driver="dual",
                     desc="全前端（lexer 改名）+ 双模 driver")),
    # Omit desugar here: check only lowers lambdas, and typecheck expects a raw AST.
    ("L4_typecheck", dict(modules=["lexer", "parser", "typecheck"],
                          driver="check",
                          desc="前端（lexer+parser）+typecheck + check driver（读源→规范化 check 结果）")),
    # L5 requires zero duplicate top-level definitions; validations_ok enforces this.
    ("L5_full", dict(modules=["lexer", "parser", "desugar", "typecheck", "compiler"],
                      driver="full",
                      bare_deps={"compiler": ["parser"]},
                      desc="整个自举编译器（前端+lower+asm+驱动）+ 多模 driver")),
])


def layer_modes(layer_key):
    return DRIVERS[LAYERS[layer_key]["driver"]]["modes"]



MATCH_TYPE = getattr(ast, "Match", None)


def top_name_list(tree):
    names = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append(node.name)
        elif isinstance(node, ast.ClassDef):
            names.append(node.name)
        elif isinstance(node, ast.Assign):
            for tg in node.targets:
                collect_target_names(tg, names)
        elif isinstance(node, ast.AnnAssign):
            collect_target_names(node.target, names)
    return names


def collect_target_names(tg, out):
    if isinstance(tg, ast.Name):
        out.append(tg.id)
    elif isinstance(tg, (ast.Tuple, ast.List)):
        for e in tg.elts:
            collect_target_names(e, out)
    elif isinstance(tg, ast.Starred):
        collect_target_names(tg.value, out)


def collect_tops(tree):
    """Top-level binding name -> {kind, line} in source order."""
    tops = collections.OrderedDict()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            tops[node.name] = dict(kind="def", line=node.lineno)
        elif isinstance(node, ast.ClassDef):
            tops[node.name] = dict(kind="class", line=node.lineno)
        elif isinstance(node, ast.Assign):
            tmp = []
            for tg in node.targets:
                collect_target_names(tg, tmp)
            for nm in tmp:
                tops[nm] = dict(kind="global", line=node.lineno)
        elif isinstance(node, ast.AnnAssign):
            tmp = []
            collect_target_names(node.target, tmp)
            for nm in tmp:
                tops[nm] = dict(kind="global", line=node.lineno)
    return tops


def collect_identifiers(tree):
    # DFS over AST fields. No breadth-first queue holding entire subtrees;
    # walk the same fields as ast.iter_child_nodes, including list elements.
    ids = set()
    pending = [tree]
    while pending:
        node = pending.pop()
        for field in node._fields:
            value = getattr(node, field, None)
            if isinstance(value, ast.AST):
                pending.append(value)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, ast.AST):
                        pending.append(item)
        if isinstance(node, ast.Name):
            ids.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            ids.add(node.name)
        elif isinstance(node, ast.arg):
            ids.add(node.arg)
        elif isinstance(node, ast.Global):
            ids.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            ids.update(node.names)
        elif isinstance(node, ast.keyword) and node.arg:
            ids.add(node.arg)
        elif MATCH_TYPE is not None:
            if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                ids.add(node.name)
            elif isinstance(node, ast.MatchMapping) and node.rest:
                ids.add(node.rest)
            elif isinstance(node, ast.MatchClass):
                ids.update(node.kwd_attrs)
    return ids



def check_entry_tail(nodes, where):
    for node in nodes:
        ok = False
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            ok = True
        if isinstance(node, ast.If):
            ok = True
        if not ok:
            raise SpliceError("trim_entry: unexpected top-level statement after main in " + where +
                              ": " + type(node).__name__)


def trim_entry(text, where):
    """Remove the trailing def main and entry call from a module (default L0..L3 behavior)."""
    tree = ast.parse(text)
    idx = -1
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx < 0:
        return text, None
    main = tree.body[idx]
    check_entry_tail(tree.body[idx + 1:], where)
    lines = text.split(NL)
    kept = lines[: main.lineno - 1]
    info = dict(dropped="def main", start_line=main.lineno,
                kept_lines=len(kept), total_lines=len(lines),
                mode="drop-entry")
    return NL.join(kept) + NL, info


def trim_keep_mains(text, where):
    """Keep def main (for renamer validation) and only trim trailing entry call statements."""
    tree = ast.parse(text)
    idx = -1
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx < 0:
        return text, None
    after = tree.body[idx + 1:]
    if not after:
        return text, None
    check_entry_tail(after, where)
    lines = text.split(NL)
    kept = lines[: after[0].lineno - 1]
    info = dict(dropped="entry call tail", start_line=after[0].lineno,
                kept_lines=len(kept), total_lines=len(lines),
                mode="keep-mains")
    return NL.join(kept) + NL, info


# Deduplicate top-level bindings shadowed across shard boundaries and never read at module load, keeping the final definition.

def top_binding_nodes(tree):
    """Top-level bindings (def/class/single-name global assign) in source order: [(name, node, kind)]."""
    out = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            out.append((node.name, node, "def"))
        elif isinstance(node, ast.ClassDef):
            out.append((node.name, node, "class"))
        elif isinstance(node, ast.Assign):
            if len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                out.append((node.targets[0].id, node, "global"))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            out.append((node.target.id, node, "global"))
    return out


def _ast_dump(node):
    return ast.dump(node, include_attributes=False)


def _is_pure_load_expr(node):
    """Side-effect-free expression with no calls (safe to discard its evaluation during dedupe)."""
    if node is None:
        return True
    if isinstance(node, ast.Constant):
        return True
    if isinstance(node, ast.Name):
        return True
    if isinstance(node, ast.Attribute):
        return _is_pure_load_expr(node.value)
    if isinstance(node, ast.Subscript):
        return _is_pure_load_expr(node.value) and _is_pure_load_expr(node.slice)
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return all(_is_pure_load_expr(e) for e in node.elts)
    if isinstance(node, ast.Dict):
        return (all(_is_pure_load_expr(k) for k in node.keys if k is not None) and
                all(_is_pure_load_expr(v) for v in node.values))
    if isinstance(node, ast.UnaryOp):
        return _is_pure_load_expr(node.operand)
    if isinstance(node, ast.BinOp):
        return _is_pure_load_expr(node.left) and _is_pure_load_expr(node.right)
    if isinstance(node, ast.BoolOp):
        return all(_is_pure_load_expr(v) for v in node.values)
    if isinstance(node, ast.Compare):
        return (_is_pure_load_expr(node.left) and
                all(_is_pure_load_expr(v) for v in node.comparators))
    if isinstance(node, ast.IfExp):
        return (_is_pure_load_expr(node.test) and _is_pure_load_expr(node.body) and
                _is_pure_load_expr(node.orelse))
    return False


def _def_header_pure(node):
    """Load-time evaluation of a dropped definition (decorators/defaults/annotations/bases) must be side-effect-free."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        if node.decorator_list:
            return False
        a = node.args
        vals = list(a.defaults) + [x for x in a.kw_defaults if x is not None]
        for x in vals:
            if not _is_pure_load_expr(x):
                return False
        for arg in list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs):
            if not _is_pure_load_expr(arg.annotation):
                return False
        if a.vararg and not _is_pure_load_expr(a.vararg.annotation):
            return False
        if a.kwarg and not _is_pure_load_expr(a.kwarg.annotation):
            return False
        return _is_pure_load_expr(node.returns)
    if isinstance(node, ast.ClassDef):
        # Class bodies execute at module load time; fail closed on duplicate class definitions.
        return False
    # Global annotations and values must be side-effect-free expressions.
    if isinstance(node, ast.AnnAssign):
        return (_is_pure_load_expr(node.annotation) and
                _is_pure_load_expr(node.value))
    return _is_pure_load_expr(node.value)


class _LoadScanner(ast.NodeVisitor):
    """Name loads executed at module load time (top-level order); skips function/method bodies."""

    def __init__(self):
        self.loads = set()

    def visit_Name(self, node):
        if isinstance(node.ctx, ast.Load):
            self.loads.add(node.id)


    def _visit_def_header(self, node):
        for d in node.decorator_list:
            self.visit(d)
        a = node.args
        for d in list(a.defaults) + [x for x in a.kw_defaults if x is not None]:
            self.visit(d)
        for arg in list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs):
            if arg.annotation is not None:
                self.visit(arg.annotation)
        if a.vararg and a.vararg.annotation is not None:
            self.visit(a.vararg.annotation)
        if a.kwarg and a.kwarg.annotation is not None:
            self.visit(a.kwarg.annotation)
        if node.returns is not None:
            self.visit(node.returns)

    def visit_FunctionDef(self, node):
        self._visit_def_header(node)

    def visit_AsyncFunctionDef(self, node):
        self._visit_def_header(node)

    def visit_Lambda(self, node):
        a = node.args
        for d in list(a.defaults) + [x for x in a.kw_defaults if x is not None]:
            self.visit(d)

    def visit_ClassDef(self, node):
        for d in node.decorator_list:
            self.visit(d)
        for b in node.bases:
            self.visit(b)
        for kw in node.keywords:
            self.visit(kw)
        for st in node.body:
            self.visit(st)


def _owner_at(owners, line):
    if line < 1 or line > len(owners):
        raise SpliceError("dedupe: line " + str(line) + " outside source segments")
    return owners[line - 1]


def _line_owners(files, parts):
    owners = []
    for f, p in zip(files, parts):
        if not p.endswith(NL):
            raise SpliceError("dedupe: segment " + f + " does not end with a newline")
        owners.extend([f] * p.count(NL))
    return owners


def _node_start_line(node):
    start = node.lineno
    for d in getattr(node, "decorator_list", []) or []:
        start = min(start, d.lineno)
    return start


def _node_end_line(node):
    return node.end_lineno or node.lineno


def _constants(node):
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Constant):
            out.add(repr(n.value))
    return out


def _alpha_dump(node):
    """Alpha-normalized function dump (local bindings -> v0..vN); returns None with nested scopes."""
    if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        return None
    for child in ast.walk(node):
        if child is node:
            continue
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda,
                              ast.ClassDef, ast.ListComp, ast.SetComp, ast.DictComp,
                              ast.GeneratorExp)):
            return None
    names = []

    def add(nm):
        if nm and nm not in names:
            names.append(nm)

    a = node.args
    for arg in list(a.posonlyargs) + list(a.args) + list(a.kwonlyargs):
        add(arg.arg)
    if a.vararg:
        add(a.vararg.arg)
    if a.kwarg:
        add(a.kwarg.arg)
    for st in ast.walk(node):
        if isinstance(st, ast.Name) and isinstance(st.ctx, (ast.Store, ast.Del)):
            add(st.id)
        elif isinstance(st, ast.ExceptHandler):
            add(st.name)
        elif MATCH_TYPE is not None:
            if isinstance(st, (ast.MatchAs, ast.MatchStar)) and st.name:
                add(st.name)
            elif isinstance(st, ast.MatchMapping) and st.rest:
                add(st.rest)
    mapping = dict([(nm, "v" + str(i)) for i, nm in enumerate(names)])
    n2 = copy.deepcopy(node)

    class Alpha(ast.NodeTransformer):
        def visit_Name(self, n):
            if n.id in mapping:
                n.id = mapping[n.id]
            return n

        def visit_arg(self, n):
            if n.arg in mapping:
                n.arg = mapping[n.arg]
            return n

        def visit_ExceptHandler(self, n):
            if n.name and n.name in mapping:
                n.name = mapping[n.name]
            self.generic_visit(n)
            return n

        if MATCH_TYPE is not None:
            def visit_MatchAs(self, n):
                if n.name and n.name in mapping:
                    n.name = mapping[n.name]
                self.generic_visit(n)
                return n

            def visit_MatchStar(self, n):
                if n.name and n.name in mapping:
                    n.name = mapping[n.name]
                return n

            def visit_MatchMapping(self, n):
                if n.rest and n.rest in mapping:
                    n.rest = mapping[n.rest]
                self.generic_visit(n)
                return n

    n2 = Alpha().visit(n2)
    return _ast_dump(n2)


def _literal_dump(node):
    """Dump with all literals blanked to <lit> (for "only literals differ" checks)."""
    n2 = copy.deepcopy(node)

    class Blank(ast.NodeTransformer):
        def visit_Constant(self, n):
            return ast.Constant(value="<lit>")

    n2 = Blank().visit(n2)
    ast.fix_missing_locations(n2)
    return _ast_dump(n2)


def dedupe_shadowed_tops(text, files, parts, where, parsed=None):
    """Drop top-level bindings shadowed by a later definition of the same name (keep the last = original override semantics).

    Called only for multi-file splice segments declaring dedupe_shadowed; returns (new text, records).
    Safety preconditions (any failure raises SpliceError, fail-closed):
      1) only def/single-name global assigns are dropped, and their load-time evaluation
         (decorators/defaults/annotations) has no calls/side effects;
      2) the dropped name is never read by module-load code between the dropped definition and the
         final definition;
      3) after dropping, the AST must match the expected AST with only those top-level nodes removed
         (text-slice self-check).
    Semantics: after module load only the last binding remains (original semantics); earlier ones
    could only be read at load time, which precondition 2 rules out, so dropping changes no
    observable behavior."""
    owners = _line_owners(files, parts)
    tree = ast.parse(text)
    dropped = shadowed_bindings(tree, owners, where)
    return _drop_shadowed(text, tree, dropped, where, parsed)


def shadowed_bindings(tree, owners, where):
    """Validate load-time safety once; share it with the native object planner."""
    grouped = collections.OrderedDict()
    for name, node, kind in top_binding_nodes(tree):
        grouped.setdefault(name, []).append((node, kind))
    dropped = []
    # Overlapping definition intervals share header scans. Only inspect
    # statements that are strictly inside at least one such interval.
    loads = {}
    for name, defs in grouped.items():
        if len(defs) < 2:
            continue
        winner, winner_kind = defs[-1]
        for loser, loser_kind in defs[:-1]:
            if not _def_header_pure(loser):
                raise SpliceError(
                    "dedupe: refusing to drop shadowed binding with load-time side "
                    "effects: " + name + " at " + _owner_at(owners, loser.lineno) +
                    ":" + str(loser.lineno) + " (" + where + ")")
            unsafe = []
            for st in tree.body:
                if st is loser or st is winner:
                    continue
                if _node_end_line(loser) < st.lineno and st.end_lineno < winner.lineno:
                    if st not in loads:
                        sc = _LoadScanner()
                        sc.visit(st)
                        loads[st] = sc.loads
                    if name in loads[st]:
                        unsafe.append(st.lineno)
            if unsafe:
                raise SpliceError(
                    "dedupe: shadowed binding " + name + " is read at module load "
                    "between definitions (lines " + repr(unsafe[:4]) + "); refusing "
                    "to drop " + _owner_at(owners, loser.lineno) + ":" +
                    str(loser.lineno) + " (" + where + ")")
            same_ast = (_ast_dump(loser) == _ast_dump(winner))
            rec = dict(name=name, loser_kind=loser_kind, winner_kind=winner_kind,
                       dropped_file=_owner_at(owners, loser.lineno),
                       dropped_line=loser.lineno,
                       dropped_end_line=_node_end_line(loser),
                       winner_file=_owner_at(owners, winner.lineno),
                       winner_line=winner.lineno,
                       same_ast=same_ast, alpha_checked=False,
                       alpha_equivalent=False, literal_only=False)
            if loser_kind == "def" and winner_kind == "def" and not same_ast:
                a = _alpha_dump(loser)
                b = _alpha_dump(winner)
                if a is not None and b is not None:
                    rec["alpha_checked"] = True
                    rec["alpha_equivalent"] = (a == b)
            if not same_ast and not rec["alpha_equivalent"]:
                if _literal_dump(loser) == _literal_dump(winner):
                    rec["literal_only"] = True
                    rec["literal_diff"] = sorted(
                        _constants(loser) ^ _constants(winner))[:6]
            dropped.append((loser, rec))
    return dropped


def _drop_shadowed(text, tree, dropped, where, parsed=None):
    if not dropped:
        if parsed is not None:
            parsed.append(tree)
        return text, []
    drop_lines = set()
    loser_ids = set(id(n) for n, _r in dropped)
    for node, _rec in dropped:
        for ln in range(_node_start_line(node), _node_end_line(node) + 1):
            drop_lines.add(ln)
    lines = text.split(NL)
    kept = [ln for i, ln in enumerate(lines, 1) if i not in drop_lines]
    new_text = NL.join(kept)
    expected = ast.Module(
        body=[n for n in tree.body if id(n) not in loser_ids], type_ignores=[])
    new_tree = ast.parse(new_text)
    # Avoid formatting two huge Python source trees on hosts with structural comparison.
    same = (ast.compare(expected, new_tree) if hasattr(ast, "compare") else
            _ast_dump(expected) == _ast_dump(new_tree))
    if not same:
        raise SpliceError("dedupe: AST mismatch after dropping shadowed tops (" +
                          where + ")")
    records = [rec for _n, rec in sorted(dropped,
                                            key=lambda nr: nr[1]["dropped_line"])]
    if parsed is not None:
        parsed.append(new_tree)
    return new_text, records


def strip_layer_imports(text, layer_files, tree=None):
    """Remove from-import lines targeting same-layer modules (names are directly visible in the file)."""
    if tree is None:
        tree = ast.parse(text)
    drop_nodes = []
    imports = collections.OrderedDict()
    for node in tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and (node.module + ".py") in layer_files:
            drop_nodes.append(node)
            for alias in node.names:
                local = alias.asname or alias.name
                imports[local] = (node.module + ".py", alias.name)
    if not drop_nodes:
        return text, [], imports
    lines = text.split(NL)
    drop = set()
    for node in drop_nodes:
        if node.col_offset != 0:
            raise SpliceError("strip_layer_imports: non-top-level import at line " + str(node.lineno))
        for ln in range(node.lineno, node.end_lineno + 1):
            drop.add(ln)
    kept = [ln for i, ln in enumerate(lines, start=1) if i not in drop]
    info = []
    for node in drop_nodes:
        info.append(dict(line=node.lineno, module=node.module,
                         names=[a.name for a in node.names]))
    return NL.join(kept) + NL, info, imports



def propose_name(name, tag, used, ids):
    if name[:1].isupper():
        base = tag.capitalize() + name
    else:
        base = name + "_" + tag
    cand = base
    k = 2
    while cand in used or cand in ids:
        cand = base + str(k)
        k += 1
    return cand


def allocate_names(mods, reserved):
    """Assign final names in reverse splice order; returns per-module local_map and rename records."""
    used = set(reserved)
    used.add("main")
    order = list(reversed([m["key"] for m in mods]))
    by_key = {m["key"]: m for m in mods}
    for key in order:
        m = by_key[key]
        # Compute identifiers once per module in plan_layer for reuse across allocation and dependency checks.
        ids = m.get("identifiers")
        if ids is None:
            ids = collect_identifiers(m["tree"])
        local = collections.OrderedDict()
        records = []
        for name, meta in m["tops"].items():
            if name not in used:
                final = name
            else:
                final = propose_name(name, m["tag"], used, ids)
                records.append(dict(old=name, new=final, kind=meta["kind"],
                                    line=meta["line"]))
            used.add(final)
            local[name] = final
        m["local_map"] = local
        m["rename_records"] = records


def effective_visible(m, by_key):
    """Module-level names visible in this module -> final name (local tops + same-layer imports)."""
    vis = collections.OrderedDict()
    for name, final in m["local_map"].items():
        vis[name] = final
    for local, (src_file, src_name) in m["imports"].items():
        src_key = MODULE_BY_FILE.get(src_file)
        if src_key is None or src_key not in by_key:
            raise SpliceError("import source module not in layer: " + src_file)
        final = by_key[src_key]["local_map"].get(src_name)
        if final is None:
            raise SpliceError("import target not a top-level name: " + src_name)
        if local in vis and vis[local] != final:
            raise SpliceError("import/local name conflict: " + local)
        vis[local] = final
    return vis



def subst_placeholders(line, resolve):
    out = []
    i = 0
    while True:
        j = line.find("@", i)
        if j < 0:
            out.append(line[i:])
            break
        k = line.find("@", j + 1)
        if k < 0:
            out.append(line[i:])
            break
        out.append(line[i:j])
        ref = line[j + 1:k]
        out.append(resolve(ref))
        i = k + 1
    return "".join(out)


def resolve_ref(ref, by_key):
    if "." not in ref:
        raise SpliceError("bad driver placeholder: " + ref)
    mod_key, name = ref.split(".", 1)
    m = by_key.get(mod_key)
    if m is None:
        raise SpliceError("driver refs module not in layer: " + ref)
    final = m["local_map"].get(name)
    if final is None:
        raise SpliceError("driver refs unknown top-level name: " + ref)
    return final


def resolve_driver_text(driver_key, by_key):
    lines = DRIVERS[driver_key]["lines"]
    out = []
    for line in lines:
        out.append(subst_placeholders(line, lambda ref: resolve_ref(ref, by_key)))
    return ensure_nl(NL.join(out))


def driver_dummy_text(driver_key):
    lines = DRIVERS[driver_key]["lines"]
    out = []
    for line in lines:
        out.append(subst_placeholders(line, lambda ref: "X"))
    return ensure_nl(NL.join(out))


def driver_reserved_names(driver_key):
    tree = ast.parse(driver_dummy_text(driver_key))
    return set(top_name_list(tree))



def scope_info(body, is_class):
    locals_ = set()
    globals_ = set()
    nonlocals_ = set()

    def visit(node):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            return
        if isinstance(node, ast.Global):
            globals_.update(node.names)
            return
        if isinstance(node, ast.Nonlocal):
            nonlocals_.update(node.names)
            return
        if isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            locals_.add(node.id)
        if isinstance(node, ast.ExceptHandler) and node.name:
            locals_.add(node.name)
        if MATCH_TYPE is not None:
            if isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
                locals_.add(node.name)
            elif isinstance(node, ast.MatchMapping) and node.rest:
                locals_.add(node.rest)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.asname:
                    locals_.add(alias.asname)
                else:
                    locals_.add(alias.name.split(".")[0])
            return
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            locals_.add(stmt.name)
            continue
        visit(stmt)
    locals_.difference_update(globals_)
    locals_.difference_update(nonlocals_)
    kind = "class" if is_class else "func"
    return dict(kind=kind, locals=locals_, globals=globals_)


def function_scope(fn):
    sc = scope_info(fn.body, False)
    a = fn.args
    for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
        sc["locals"].add(x.arg)
    if a.vararg:
        sc["locals"].add(a.vararg.arg)
    if a.kwarg:
        sc["locals"].add(a.kwarg.arg)
    return sc


TRY_TYPES = (ast.Try, ast.TryStar) if hasattr(ast, "TryStar") else (ast.Try,)


class ModuleRenamer:
    """Rewrite names in module source that refer to module-level bindings to their final names (semantics preserved)."""

    def __init__(self, text, vis_map):
        self.lines = text.split(NL)
        self.map = collections.OrderedDict()
        for name, final in vis_map.items():
            if final != name:
                self.map[name] = final
        self.edits = []
        self.scopes = []

    def add_edit(self, lineno, col, end_col, old, new):
        got = self.lines[lineno - 1][col:end_col]
        if got != old:
            raise SpliceError("rename edit mismatch at line " + str(lineno) +
                              ": " + repr(got) + " != " + repr(old))
        self.edits.append(dict(line=lineno, col=col, end=end_col, old=old, new=new))

    def rename_name(self, node):
        self.add_edit(node.lineno, node.col_offset, node.end_col_offset,
                      node.id, self.map[node.id])

    def def_name_pos(self, node):
        line = self.lines[node.lineno - 1]
        i = node.col_offset
        while i < len(line) and line[i] == " ":
            i += 1
        if line.startswith("async def ", i):
            i += 10
        elif line.startswith("def ", i):
            i += 4
        elif line.startswith("class ", i):
            i += 6
        else:
            raise SpliceError("def_name_pos: no def/class at line " + str(node.lineno))
        while i < len(line) and line[i] == " ":
            i += 1
        j = i
        while j < len(line) and (line[j].isalnum() or line[j] == "_"):
            j += 1
        if line[i:j] != node.name:
            raise SpliceError("def_name_pos: name mismatch " + repr(line[i:j]) +
                              " != " + repr(node.name))
        return i, j

    def rename_def(self, node):
        i, j = self.def_name_pos(node)
        self.add_edit(node.lineno, i, j, node.name, self.map[node.name])

    def resolve_load(self, name):
        if name not in self.map:
            return False
        seen_func = False
        for sc in reversed(self.scopes):
            if sc["kind"] == "class":
                if not seen_func and name in sc["locals"]:
                    return False
            else:
                seen_func = True
                if name in sc["globals"]:
                    return True
                if name in sc["locals"]:
                    return False
        return True

    def visit_store_name(self, node):
        if not self.scopes:
            if node.id in self.map:
                self.rename_name(node)
            return
        sc = self.scopes[-1]
        if node.id in sc["globals"] and node.id in self.map:
            self.rename_name(node)

    def visit_target(self, node):
        if isinstance(node, ast.Name):
            self.visit_store_name(node)
        elif isinstance(node, (ast.Tuple, ast.List)):
            for e in node.elts:
                self.visit_target(e)
        elif isinstance(node, ast.Starred):
            self.visit_target(node.value)
        elif isinstance(node, ast.Attribute):
            self.visit_expr(node.value)
        elif isinstance(node, ast.Subscript):
            self.visit_expr(node.value)
            self.visit_expr(node.slice)
        else:
            self.visit_expr(node)

    def visit_expr(self, node):
        if node is None:
            return
        if isinstance(node, ast.Name):
            if isinstance(node.ctx, ast.Load) and self.resolve_load(node.id):
                self.rename_name(node)
            return
        if isinstance(node, ast.Attribute):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Subscript):
            self.visit_expr(node.value)
            self.visit_expr(node.slice)
            return
        if isinstance(node, ast.Slice):
            self.visit_expr(node.lower)
            self.visit_expr(node.upper)
            self.visit_expr(node.step)
            return
        if isinstance(node, ast.Call):
            self.visit_expr(node.func)
            for a in node.args:
                self.visit_expr(a)
            for k in node.keywords:
                self.visit_expr(k.value)
            return
        if isinstance(node, ast.BinOp):
            self.visit_expr(node.left)
            self.visit_expr(node.right)
            return
        if isinstance(node, ast.UnaryOp):
            self.visit_expr(node.operand)
            return
        if isinstance(node, ast.BoolOp):
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.Compare):
            self.visit_expr(node.left)
            for c in node.comparators:
                self.visit_expr(c)
            return
        if isinstance(node, ast.IfExp):
            self.visit_expr(node.test)
            self.visit_expr(node.body)
            self.visit_expr(node.orelse)
            return
        if isinstance(node, ast.Starred):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.NamedExpr):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.JoinedStr):
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.FormattedValue):
            self.visit_expr(node.value)
            self.visit_expr(node.format_spec)
            return
        if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
            for e in node.elts:
                self.visit_expr(e)
            return
        if isinstance(node, ast.Dict):
            for k in node.keys:
                self.visit_expr(k)
            for v in node.values:
                self.visit_expr(v)
            return
        if isinstance(node, ast.Lambda):
            a = node.args
            for d in a.defaults:
                self.visit_expr(d)
            for d in a.kw_defaults:
                self.visit_expr(d)
            names = set()
            for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
                names.add(x.arg)
            if a.vararg:
                names.add(a.vararg.arg)
            if a.kwarg:
                names.add(a.kwarg.arg)
            self.scopes.append(dict(kind="func", locals=names, globals=set()))
            self.visit_expr(node.body)
            self.scopes.pop()
            return
        if isinstance(node, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):
            self.visit_comp(node)
            return
        if isinstance(node, ast.Constant):
            return
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.expr):
                self.visit_expr(ch)

    def visit_comp(self, node):
        gens = node.generators
        self.visit_expr(gens[0].iter)
        names = set()
        for g in gens:
            tmp = []
            collect_target_names(g.target, tmp)
            names.update(tmp)
        self.scopes.append(dict(kind="func", locals=names, globals=set()))
        for i, g in enumerate(gens):
            if i > 0:
                self.visit_expr(g.iter)
            for cond in g.ifs:
                self.visit_expr(cond)
        if isinstance(node, ast.DictComp):
            self.visit_expr(node.key)
            self.visit_expr(node.value)
        else:
            self.visit_expr(node.elt)
        self.scopes.pop()

    def visit_funcdef(self, node):
        for d in node.decorator_list:
            self.visit_expr(d)
        a = node.args
        anns = []
        for x in list(getattr(a, "posonlyargs", [])) + list(a.args) + list(a.kwonlyargs):
            if x.annotation is not None:
                anns.append(x.annotation)
        if a.vararg is not None and a.vararg.annotation is not None:
            anns.append(a.vararg.annotation)
        if a.kwarg is not None and a.kwarg.annotation is not None:
            anns.append(a.kwarg.annotation)
        if node.returns is not None:
            anns.append(node.returns)
        for an in anns:
            self.visit_expr(an)
        for d in a.defaults:
            self.visit_expr(d)
        for d in a.kw_defaults:
            self.visit_expr(d)
        is_module = not self.scopes
        if is_module and node.name in self.map:
            self.rename_def(node)
        self.scopes.append(function_scope(node))
        for s in node.body:
            self.visit_stmt(s)
        self.scopes.pop()

    def visit_classdef(self, node):
        for d in node.decorator_list:
            self.visit_expr(d)
        for b in node.bases:
            self.visit_expr(b)
        for k in node.keywords:
            self.visit_expr(k.value)
        if not self.scopes and node.name in self.map:
            self.rename_def(node)
        self.scopes.append(scope_info(node.body, True))
        for s in node.body:
            self.visit_stmt(s)
        self.scopes.pop()

    def _visit_pattern_bind(self, name):
        if not name or name not in self.map:
            return
        if not self.scopes or name in self.scopes[-1]["globals"]:
            raise SpliceError("rename: global pattern binding not supported: " + name)

    def visit_pattern(self, node):
        if node is None:
            return
        if isinstance(node, ast.MatchValue):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.MatchSingleton):
            return
        if isinstance(node, ast.MatchSequence):
            for p in node.patterns:
                self.visit_pattern(p)
            return
        if isinstance(node, ast.MatchMapping):
            for k in node.keys:
                self.visit_expr(k)
            for p in node.patterns:
                self.visit_pattern(p)
            self._visit_pattern_bind(node.rest)
            return
        if isinstance(node, ast.MatchClass):
            self.visit_expr(node.cls)
            for p in node.patterns:
                self.visit_pattern(p)
            for p in node.kwd_patterns:
                self.visit_pattern(p)
            return
        if isinstance(node, ast.MatchStar):
            self._visit_pattern_bind(node.name)
            return
        if isinstance(node, ast.MatchAs):
            if node.pattern is not None:
                self.visit_pattern(node.pattern)
            self._visit_pattern_bind(node.name)
            return
        if isinstance(node, ast.MatchOr):
            for p in node.patterns:
                self.visit_pattern(p)
            return
        raise SpliceError("rename: unsupported pattern " + type(node).__name__)

    def visit_stmt(self, node):
        if MATCH_TYPE is not None and isinstance(node, MATCH_TYPE):
            self.visit_expr(node.subject)
            for case in node.cases:
                self.visit_pattern(case.pattern)
                if case.guard is not None:
                    self.visit_expr(case.guard)
                for stmt in case.body:
                    self.visit_stmt(stmt)
            return
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            self.visit_funcdef(node)
            return
        if isinstance(node, ast.ClassDef):
            self.visit_classdef(node)
            return
        if isinstance(node, ast.Assign):
            for tg in node.targets:
                self.visit_target(tg)
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.AnnAssign):
            self.visit_target(node.target)
            self.visit_expr(node.annotation)
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.AugAssign):
            self.visit_target(node.target)
            self.visit_expr(node.value)
            return
        if isinstance(node, (ast.For, ast.AsyncFor)):
            self.visit_target(node.target)
            self.visit_expr(node.iter)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.While):
            self.visit_expr(node.test)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.If):
            self.visit_expr(node.test)
            for s in node.body:
                self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            return
        if isinstance(node, (ast.With, ast.AsyncWith)):
            for item in node.items:
                self.visit_expr(item.context_expr)
                if item.optional_vars is not None:
                    self.visit_target(item.optional_vars)
            for s in node.body:
                self.visit_stmt(s)
            return
        if isinstance(node, TRY_TYPES):
            for s in node.body:
                self.visit_stmt(s)
            for h in node.handlers:
                if h.type is not None:
                    self.visit_expr(h.type)
                for s in h.body:
                    self.visit_stmt(s)
            for s in node.orelse:
                self.visit_stmt(s)
            for s in node.finalbody:
                self.visit_stmt(s)
            return
        if isinstance(node, ast.Raise):
            self.visit_expr(node.exc)
            self.visit_expr(node.cause)
            return
        if isinstance(node, ast.Return):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Expr):
            self.visit_expr(node.value)
            return
        if isinstance(node, ast.Assert):
            self.visit_expr(node.test)
            self.visit_expr(node.msg)
            return
        if isinstance(node, ast.Delete):
            for tg in node.targets:
                self.visit_target(tg)
            return
        if isinstance(node, (ast.Pass, ast.Break, ast.Continue)):
            return
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            return
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            for name in node.names:
                if name in self.map:
                    raise SpliceError("rename: global declaration rename not supported: " + name)
            return
        raise SpliceError("rename: unsupported statement " + type(node).__name__)

    # With no substitutions, expression visits and scope tables cannot
    # produce edits. Still reject every statement form unsupported below.
    _identity_stmts = frozenset((ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef,
        ast.Assign, ast.AnnAssign, ast.AugAssign, ast.For, ast.AsyncFor, ast.While,
        ast.If, ast.With, ast.AsyncWith, ast.Raise, ast.Return, ast.Expr, ast.Assert,
        ast.Delete, ast.Pass, ast.Break, ast.Continue, ast.Import, ast.ImportFrom,
        ast.Global, ast.Nonlocal, *TRY_TYPES,
        *((MATCH_TYPE,) if MATCH_TYPE is not None else ())))

    def check_identity(self, body):
        for node in body:
            if type(node) not in self._identity_stmts:
                raise SpliceError("rename: unsupported statement " + type(node).__name__)
            if MATCH_TYPE is not None and isinstance(node, MATCH_TYPE):
                for c in node.cases:
                    self.check_identity(c.body)
            if isinstance(node, (ast.For, ast.AsyncFor, ast.While, ast.If, *TRY_TYPES)):
                self.check_identity(node.orelse)
            if isinstance(node, TRY_TYPES):
                for h in node.handlers:
                    self.check_identity(h.body)
                self.check_identity(node.finalbody)
            if hasattr(node, "body"):
                self.check_identity(node.body)

    def run(self, tree):
        if not self.map:
            self.check_identity(tree.body)
            return NL.join(self.lines)
        for node in tree.body:
            self.visit_stmt(node)
        return self.apply()

    def apply(self):
        by_line = collections.defaultdict(list)
        for e in self.edits:
            by_line[e["line"]].append(e)
        out = list(self.lines)
        for ln in by_line:
            s = out[ln - 1]
            lst = sorted(by_line[ln], key=lambda e: e["col"], reverse=True)
            last = None
            for e in lst:
                if last is not None and e["end"] > last:
                    raise SpliceError("overlapping rename edits at line " + str(ln))
                last = e["col"]
                s = s[: e["col"]] + e["new"] + s[e["end"]:]
            out[ln - 1] = s
        return NL.join(out)



class InverseRenamer(ast.NodeTransformer):
    def __init__(self, inv):
        self.inv = inv

    def visit_Name(self, node):
        if node.id in self.inv:
            node.id = self.inv[node.id]
        return node

    def visit_FunctionDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_AsyncFunctionDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_ClassDef(self, node):
        if node.name in self.inv:
            node.name = self.inv[node.name]
        self.generic_visit(node)
        return node

    def visit_Global(self, node):
        node.names = [self.inv.get(x, x) for x in node.names]
        return node


def token_pairs(text):
    try:
        return [(t.type, t.string) for t in tokenize.generate_tokens(io.StringIO(text).readline)]
    except tokenize.TokenError as e:
        raise SpliceError("tokenize failed: " + str(e))


def validate_rename(before, after, forward, label):
    res = dict(label=label, ast_ok=False, token_ok=False, renamed=0, detail="")
    inv = {}
    marks = {}
    for old, new in forward.items():
        if old == new:
            continue
        res["renamed"] += 1
        inv[new] = old
        marks[old] = "<R:" + old + ">"
        marks[new] = "<R:" + old + ">"
    if not inv:
        # Fast path: with no renames, before == after guarantees identical tokens and AST.
        if before != after:
            res["detail"] = "no renames but text changed"
            return res
        res["token_ok"] = True
        res["ast_ok"] = True
        return res
    ta = token_pairs(before)
    tb = token_pairs(after)
    na = [(t, marks.get(s, s) if t == tokenize.NAME else s) for (t, s) in ta]
    nb = [(t, marks.get(s, s) if t == tokenize.NAME else s) for (t, s) in tb]
    if na != nb:
        i = 0
        while i < min(len(na), len(nb)) and na[i] == nb[i]:
            i += 1
        res["detail"] = "token diff at " + str(i) + ": " + repr(na[i:i + 3]) + " vs " + repr(nb[i:i + 3])
        return res
    res["token_ok"] = True
    tree_a = ast.parse(before)
    tree_b = ast.parse(after)
    tree_b2 = InverseRenamer(inv).visit(tree_b)
    if hasattr(ast, "compare") and ast.compare(tree_a, tree_b2):
        res["ast_ok"] = True
        return res
    da = ast.dump(tree_a, include_attributes=False)
    db = ast.dump(tree_b2, include_attributes=False)
    if da != db:
        res["detail"] = "ast dump diff (len " + str(len(da)) + " vs " + str(len(db)) + ")"
        return res
    res["ast_ok"] = True
    return res



def module_files(meta):
    if "files" in meta:
        return list(meta["files"])
    return [meta["file"]]


def trim_keep_entry_text(text):
    """Keep mode for multi-segment modules: truncate from the last if __name__ guard line (keeps def main)."""
    lines = text.split(NL)
    for i in range(len(lines) - 1, -1, -1):
        if lines[i].startswith("if __name__"):
            return NL.join(lines[:i]) + NL
    return text


def module_source(meta, mains, snap=None, parsed=None):
    """Return (trimmed text, original line count, trim info); files segments are joined in manifest order.

    Serial reference keeps the full layer layout; production builds call this per logical group.
    Split segments may start mid-class-body (not independently parseable), so multi-segment
    entry-tail trimming happens at the text level (selfhost_manifest.cut_tail_main, same semantics
    as trim_entry). Optional snap dict records the sha256 of each file content read here, so the
    incremental cache can persist a fingerprint of the same content (avoids re-reading disk after
    the read and racing).
    """
    def note(name, text):
        if snap is not None:
            snap[name] = sha256_text(text)
        return text

    if "files" in meta:
        parts = []
        cuts = []
        total = 0
        join_cut = meta.get("cut_main_join") or []
        fi = 0
        while fi < len(meta["files"]):
            f = meta["files"][fi]
            if f in join_cut:
                # Concatenate trailing shards in the same group before trimming a split def main.
                joined = ""
                while fi < len(meta["files"]):
                    tf = meta["files"][fi]
                    t = note(tf, read_text(source_path(tf)))
                    total += len(t.split(NL))
                    joined += t
                    fi += 1
                t2 = selfhost_manifest.cut_tail_main(joined)
                if t2 != joined:
                    cuts.append(dict(file=f, trim=dict(dropped="def main", file=f,
                                                   kept_lines=len(t2.split(NL)),
                                                   total_lines=len(joined.split(NL)),
                                                   mode="drop-entry-join")))
                parts.append(t2)
                break
            t = note(f, read_text(source_path(f)))
            total += len(t.split(NL))
            if f == meta.get("trim_entry_file"):
                t, info = (trim_keep_mains if mains == "keep" else trim_entry)(t, f)
                if info:
                    cuts.append(dict(file=f, trim=info))
            elif f in meta.get("cut_main", []):
                if mains == "keep":
                    # keep mode retains def main and strips only the trailing entry call/guard.
                    t2 = trim_keep_entry_text(t)
                    info = dict(file=f, mode="keep-mains", dropped="entry call tail",
                                kept_lines=len(t2.split(NL)),
                                total_lines=len(t.split(NL)))
                else:
                    t2 = selfhost_manifest.cut_tail_main(t)
                    info = None
                    if t2 != t:
                        info = dict(dropped="def main", file=f,
                                    kept_lines=len(t2.split(NL)),
                                    total_lines=len(t.split(NL)), mode="drop-entry")
                if info:
                    cuts.append(dict(file=f, trim=info))
                t = t2
            parts.append(t)
            fi += 1
        text = "".join(parts)
        dedupe = []
        if meta.get("dedupe_shadowed"):
            text, dedupe = dedupe_shadowed_tops(
                text, list(meta["files"]), parts, "+".join(meta["files"]), parsed)
        return text, total, dict(mode="multi-file", start_line=0,
                                 cuts=cuts, files=list(meta["files"]),
                                 dedupe=dedupe)
    path = source_path(meta["file"])
    orig = note(meta["file"], read_text(path))
    if mains == "keep":
        trimmed, trim_info = trim_keep_mains(orig, meta["file"])
    else:
        trimmed, trim_info = trim_entry(orig, meta["file"])
    return trimmed, len(orig.split(NL)), trim_info


def check_bare_deps(mods, layer_key):
    """Self-host splice convention: modules in a layer may reference bare names without imports; renaming a referenced name would silently break the link."""
    deps = LAYERS[layer_key].get("bare_deps") or {}
    by_key = {m["key"]: m for m in mods}
    ids = {}
    for m in mods:
        got = m.get("identifiers")
        ids[m["key"]] = got if got is not None else collect_identifiers(m["tree"])
    for user, targets in deps.items():
        if user not in by_key:
            continue
        for tgt in targets:
            if tgt not in by_key:
                continue
            src = by_key[tgt]
            for name, final in src["local_map"].items():
                if final != name and name in ids[user]:
                    raise SpliceError("bare cross-ref broken: " + layer_key + " " + user +
                                      " uses " + name + ", but " + tgt +
                                      " renamed it to " + final)


def plan_layer(layer_key, mains, cache=None):
    spec = LAYERS[layer_key]
    layer_files = set()
    for k in spec["modules"]:
        for f in module_files(MODULES[k]):
            layer_files.add(f)
    mods = []
    for mk in spec["modules"]:
        meta = MODULES[mk]
        prep = cache.load_prep(meta, mains, layer_files) if cache is not None else None
        if prep is not None:
            # Key includes the source SHA, so cached text/tops/identifiers match module_source byte-for-byte.
            stripped = prep["text"]
            orig_lines = prep["orig_lines"]
            trim_info = prep["trim"]
            strip_info = prep["stripped_imports"]
            imports = prep["imports"]
            tops = prep["tops"]
            identifiers = prep["identifiers"]
            tree = None  # parse lazily on rename cache miss
        else:
            if cache is not None:
                cache.prep_misses += 1
            snap = {} if cache is not None else None
            # Reuse only the exact AST of this invocation, never a prior verdict.
            parsed = []
            trimmed, orig_lines, trim_info = module_source(meta, mains, snap, parsed)
            tree = parsed[0] if parsed else ast.parse(trimmed)
            stripped, strip_info, imports = strip_layer_imports(trimmed, layer_files, tree)
            if stripped != trimmed:
                tree = ast.parse(stripped)
            tops = collect_tops(tree)
            identifiers = collect_identifiers(tree)
            if cache is not None:
                cache.store_prep(meta, mains, layer_files,
                                 dict(text=stripped, orig_lines=orig_lines,
                                      trim=trim_info, stripped_imports=strip_info,
                                      imports=imports, tops=tops,
                                      identifiers=identifiers), snap=snap)
        mfiles = module_files(meta)
        mods.append(dict(key=mk, file=meta.get("file") or "+".join(mfiles),
                         files=mfiles, tag=meta["tag"],
                         path=source_path(mfiles[0]),
                         desc=meta["desc"], orig_lines=orig_lines,
                         trim=trim_info, stripped_imports=strip_info, imports=imports,
                         text=stripped, tree=tree, tops=tops,
                         identifiers=identifiers,
                         lines=len(stripped.split(NL))))
    reserved = driver_reserved_names(spec["driver"])
    allocate_names(mods, reserved)
    by_key = {m["key"]: m for m in mods}
    for m in mods:
        m["visible"] = effective_visible(m, by_key)
        label = layer_key + "/" + m["key"]
        cached = cache.load(m["text"], m["visible"]) if cache is not None else None
        if cached is not None:
            m["text2"] = cached["text2"]
            m["edits"] = cached["edits"]
            m["validation"] = cached["validation"]
            m["validation"]["label"] = label
        else:
            if cache is not None:
                cache.misses += 1
            if m["tree"] is None:
                m["tree"] = ast.parse(m["text"])
            renamer = ModuleRenamer(m["text"], m["visible"])
            m["text2"] = renamer.run(m["tree"])
            m["edits"] = len(renamer.edits)
            m["validation"] = validate_rename(m["text"], m["text2"], m["visible"], label)
            if cache is not None:
                cache.store(m["text"], m["visible"], m["text2"], m["edits"],
                            m["validation"])
        if not (m["validation"]["ast_ok"] and m["validation"]["token_ok"]):
            raise SpliceError("rename validation failed for " + label +
                              ": " + m["validation"]["detail"])
    check_bare_deps(mods, layer_key)
    driver_text = resolve_driver_text(spec["driver"], by_key)
    parts = [ensure_nl(m["text2"]) for m in mods]
    parts.append(ensure_nl(driver_text))
    spliced = "".join(parts)
    for mk in MODULES:
        if "@" + mk + "." in spliced:
            raise SpliceError("unresolved driver placeholder in " + layer_key + ": " + mk)
    tree = ast.parse(spliced)
    if layer_key == "L5_full":
        spliced = selfhost_manifest.native_source(spliced)
    names = top_name_list(tree)
    counts = collections.Counter(names)
    dup = sorted([name for name, cnt in counts.items() if cnt > 1])
    dedupe = [dict(module=m["key"], **rec) for m in mods
              for rec in ((m.get("trim") or {}).get("dedupe") or [])]
    return dict(key=layer_key, desc=spec["desc"], spec=spec, mods=mods,
                driver_key=spec["driver"], driver_text=driver_text,
                text=spliced, lines=len(spliced.split(NL)), sha=sha16(spliced),
                dup_tops=dup, top_count=len(names), top_names=names,
                dedupe=dedupe)


def compact_layer(info, path, driver_path):
    mods = []
    for m in info["mods"]:
        mods.append(dict(key=m["key"], file=m["file"], files=m["files"], tag=m["tag"],
                         path=m["path"],
                         desc=m["desc"], orig_lines=m["orig_lines"], lines=m["lines"],
                         trim=m["trim"], stripped_imports=m["stripped_imports"],
                         imported_names=sorted(m["imports"].keys()),
                         rename=m["rename_records"], edits=m["edits"],
                         validation=m["validation"], sha=sha16(m["text2"]),
                         dedupe=((m.get("trim") or {}).get("dedupe") or [])))
    return dict(key=info["key"], desc=info["desc"], path=path, lines=info["lines"],
                sha=info["sha"], dup_tops=info["dup_tops"],
                allow_dup_tops=bool(info["spec"].get("allow_dup_tops")),
                top_count=info["top_count"], modules=mods, dedupe=info["dedupe"],
                driver=dict(key=info["driver_key"], path=driver_path,
                            lines=len(info["driver_text"].split(NL)),
                            sha=sha16(info["driver_text"]),
                            text=info["driver_text"]))


def _write_layer(layer_key, info, amal_dir, drv_dir, keep_driver_text):
    path = os.path.join(amal_dir, layer_key + ".py")
    write_text(path, info["text"])
    driver_path = os.path.join(drv_dir, info["driver_key"] + ".py")
    write_text(driver_path, info["driver_text"])
    if layer_key == "L5_full":
        selfhost_manifest.stage_jobs_abi(amal_dir)
    row = compact_layer(info, path, driver_path)
    if not keep_driver_text:
        row["driver"].pop("text", None)
    return row


def _gen_small_layers(keys, mains, amal_dir, drv_dir):
    # Return only the compact rows, never pickle ASTs or cache verdicts.
    return {key: _write_layer(key, plan_layer(key, mains), amal_dir, drv_dir, False)
            for key in keys}


def generate_all(work, mains, keep_driver_text=False, layer_keys=None, cache=None, parallel_gen=False):
    amal_dir = os.path.join(work, "amal")
    drv_dir = os.path.join(work, "drivers")
    os.makedirs(amal_dir, exist_ok=True)
    os.makedirs(drv_dir, exist_ok=True)
    layers = collections.OrderedDict()
    internal = collections.OrderedDict()
    keys = list(layer_keys) if layer_keys else list(LAYERS)
    if parallel_gen and not cache and not keep_driver_text and keys == list(LAYERS) and keys[-1] == "L5_full":
        # The small layers have distinct drivers. The caller joins the worker
        # and checks every layer before publishing a single manifest.
        import multiprocessing
        with concurrent.futures.ProcessPoolExecutor(1, mp_context=multiprocessing.get_context("spawn")) as pool:
            earlier = pool.submit(_gen_small_layers, keys[:-1], mains, amal_dir, drv_dir)
            last = keys[-1]
            current = _write_layer(last, plan_layer(last, mains), amal_dir, drv_dir, False)
            layers.update(earlier.result())
            layers[last] = current
    else:
        for layer_key in keys:
            info = plan_layer(layer_key, mains, cache)
            internal[layer_key] = info
            layers[layer_key] = _write_layer(layer_key, info, amal_dir, drv_dir, keep_driver_text)
    manifest = dict(
        schema="r37-splice/1",
        generated_at=iso_now(),
        root=ROOT,
        selfhost=SELFHOST,
        mains=mains,
        modules=[dict(key=k, file=MODULES[k].get("file") or "+".join(module_files(MODULES[k])),
                      files=module_files(MODULES[k]), tag=MODULES[k]["tag"],
                      desc=MODULES[k]["desc"]) for k in MODULES],
        layers=layers,
    )
    write_text(os.path.join(work, "manifest.json"),
               json.dumps(manifest, indent=1, ensure_ascii=False) + NL)
    return manifest, internal


def validations_ok(manifest):
    for layer_key in manifest["layers"]:
        lay = manifest["layers"][layer_key]
        if lay["dup_tops"] and not lay.get("allow_dup_tops"):
            return False, layer_key + " dup_tops=" + repr(lay["dup_tops"])
        for m in lay["modules"]:
            v = m["validation"]
            if not (v["ast_ok"] and v["token_ok"]):
                return False, layer_key + "/" + m["key"] + ": " + v["detail"]
    return True, ""



def resolve_stage0(arg):
    cands = []
    if arg:
        cands.append(arg)
    env = os.environ.get("PYADAMAS_STAGE0")
    if env:
        cands.append(env)
    cands += [os.path.join(ROOT, "build", "lead", "pyadamas"),
              os.path.join(ROOT, "build", "dev", "pyadamas"),
              os.path.join(ROOT, "build", "release", "pyadamas")]
    w = shutil.which("pyadamas")
    if w:
        cands.append(w)
    for c in cands:
        if c and os.access(c, os.X_OK):
            return os.path.abspath(c)
    return os.path.abspath(arg or cands[0])


def stage0_version(stage0):
    rc, out, err = run_bytes([stage0, "--version"], timeout=30)
    text = dec(out).strip() if rc == 0 else dec(err).strip()
    return text.split(NL)[0] if text else ""


def git_info():
    rc, out, err = run_bytes(["git", "-C", ROOT, "rev-parse", "HEAD"], timeout=30)
    head = dec(out).strip() if rc == 0 else ""
    rc, out, err = run_bytes(["git", "-C", ROOT, "rev-parse", "--abbrev-ref", "HEAD"], timeout=30)
    br = dec(out).strip() if rc == 0 else ""
    return dict(head=head, branch=br, root=ROOT)


def corpus_files(limit):
    files = sorted(glob.glob(os.path.join(CORPUS_DIR, "*.py")))
    if limit and limit > 0:
        files = files[:limit]
    return files


def first_error_line(stderr):
    """check_diff behavior: line number of the first stderr line containing ": error:" (second colon-separated field)."""
    for ln in dec(stderr).split(NL):
        if "error:" not in ln:
            continue
        parts = ln.split(":")
        if len(parts) >= 2:
            s = parts[1].strip()
            if s.isdigit():
                return int(s)
    return 0


def stage0_check_ref(stage0, path):
    """Reference compiler check -> (rc, normalized dump); same byte behavior as the L4 check driver."""
    rc, out, err = run_bytes([stage0, "check", path], timeout=180)
    if rc == 0:
        text = "check: ok" + NL
    else:
        line = first_error_line(err)
        if line <= 0:
            line = 1
        text = "check: error line=" + str(line) + NL
    return rc, text.encode("utf-8", "surrogateescape")


def layer_ref_modes(layers=None):
    refs = []
    for layer_key in (layers or LAYERS):
        for (mode, _p) in layer_modes(layer_key):
            ref = MODE_META[mode]["ref"]
            if ref not in refs:
                refs.append(ref)
    return refs


def check_stage0_refs(stage0, path, ref_modes):
    refs = {}
    for ref in ref_modes:
        if ref == "check":
            refs[ref] = stage0_check_ref(stage0, path)
        else:
            rc, out, _ = run_bytes([stage0, ref, path], timeout=180)
            refs[ref] = (rc, out)
    return refs


def check_match(meta, rc, out, ref_rc, ref_out):
    if meta["ref"] == "check":
        return (out == ref_out) and ((rc == 0) == (ref_rc == 0))
    return ref_rc == 0 and rc == 0 and out == ref_out


def build_layers(stage0, work, manifest):
    bdir = os.path.join(work, "bin")
    os.makedirs(bdir, exist_ok=True)
    bins = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        exe = os.path.join(bdir, layer_key)
        t0 = time.time()
        rc, out, err = run_bytes([stage0, "build", "-O2", "-o", exe, info["path"]], timeout=600)
        ms = int((time.time() - t0) * 1000)
        bins[layer_key] = dict(exe=exe, rc=rc, ms=ms, error=first_err(err))
        say("  build %-12s rc=%-2d %6d ms" % (layer_key, rc, ms))
    return bins


def corpus_runners(layer_bins):
    runners = []
    for layer_key in LAYERS:
        if layer_key not in layer_bins:
            continue
        for (mode, prefix) in layer_modes(layer_key):
            runners.append(dict(layer=layer_key, mode=mode, prefix=list(prefix),
                                exe=layer_bins[layer_key]["exe"]))
    return runners


def baseline_corpus(stage0, layer_bins, limit, jobs, layers=None):
    """Diff tokens/ast/check across the full tests/run corpus. layers=None runs all layers;
    layers=["L5_full"] runs only L5 (for the L5 baseline regression script, skipping L0-L4 build/diff)."""
    target = list(layers) if layers else list(LAYERS)
    files = corpus_files(limit)
    runners = [r for r in corpus_runners(layer_bins) if r["layer"] in target]
    ref_modes = layer_ref_modes(target)

    def one(path):
        rel = os.path.relpath(path, ROOT)
        refs = check_stage0_refs(stage0, path, ref_modes)
        statuses = []
        for r in runners:
            argv = [r["exe"]] + r["prefix"] + [path]
            rc, out, err = run_bytes(argv, timeout=180)
            meta = MODE_META[r["mode"]]
            ref_rc, ref_out = refs[meta["ref"]]
            ref_ok = True if meta["ref"] == "check" else (ref_rc == 0)
            statuses.append(dict(file=rel, layer=r["layer"], mode=r["mode"], rc=rc,
                                 ref_ok=ref_ok,
                                 match=(ref_ok and check_match(meta, rc, out,
                                                               ref_rc, ref_out)),
                                 error=first_err(err)))
        return statuses

    counts = collections.OrderedDict()
    for layer_key in target:
        counts[layer_key] = collections.OrderedDict()
        for (mode, _prefix) in layer_modes(layer_key):
            counts[layer_key][mode] = dict(ref=0, ok=0, bad=0, same=0, diff=0, run_err=0)
    fails = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for statuses in ex.map(one, files):
            for row in statuses:
                c = counts[row["layer"]][row["mode"]]
                if not row["ref_ok"]:
                    continue
                c["ref"] += 1
                if row["match"]:
                    c["ok"] += 1
                    c["same"] += 1
                else:
                    c["bad"] += 1
                    meta = MODE_META[row["mode"]]
                    if meta["ref"] == "check":
                        if row["rc"] not in (0, 1):
                            c["run_err"] += 1
                        else:
                            c["diff"] += 1
                    elif row["rc"] != 0:
                        c["run_err"] += 1
                    else:
                        c["diff"] += 1
                    if len(fails) < 16 and (MODE_META[row["mode"]]["semantic"] or row["rc"] != 0):
                        fails.append(dict(file=row["file"], layer=row["layer"],
                                          mode=row["mode"], rc=row["rc"],
                                          error=row["error"]))
    baseline_ok = True
    expected = collections.OrderedDict()
    for layer_key in target:
        for (mode, _prefix) in layer_modes(layer_key):
            meta = MODE_META[mode]
            expected[layer_key + ":" + mode] = bool(meta["semantic"])
            if meta["semantic"] and counts[layer_key][mode]["bad"] != 0:
                baseline_ok = False
    return dict(files=len(files), layers=counts, baseline_ok=baseline_ok,
                semantic_layers=list(expected.keys()), fails=fails)



def cut_at_main(text, where):
    tree = ast.parse(text)
    idx = None
    for i, node in enumerate(tree.body):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "main":
            idx = i
    if idx is None:
        raise SpliceError("cut_at_main: no main in " + where)
    lines = text.split(NL)
    return ensure_nl(NL.join(lines[: tree.body[idx].lineno - 1]))


def build_pa_compiler(stage0, work):
    # Concatenate compiler sources in explicit manifest order (no globs).
    src = selfhost_manifest.compiler_text()
    src_path = os.path.join(work, "pa_compiler_src.py")
    selfhost_manifest.stage_jobs_abi(work)
    write_text(src_path, src)
    exe = os.path.join(work, "pa_compiler")
    t0 = time.time()
    rc, out, err = run_bytes([stage0, "build", "-O2", "-o", exe, src_path], timeout=600)
    ms = int((time.time() - t0) * 1000)
    return dict(exe=exe, src=src_path, rc=rc, ms=ms, lines=len(src.split(NL)),
                error=first_err(err))


def probe_layers_canonical(pc, manifest, work):
    adir = os.path.join(work, "pa_attempts")
    os.makedirs(adir, exist_ok=True)
    rows = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        out = os.path.join(adir, layer_key + ".s")
        ir = out + ".ir"
        for p in (out, ir):
            if os.path.exists(p):
                os.remove(p)
        t0 = time.time()
        rc, outb, errb = run_bytes([pc, info["path"], out, "--mode=canonical"], timeout=600)
        ms = int((time.time() - t0) * 1000)
        asm = (rc == 0 and os.path.exists(out))
        msg = "" if rc == 0 else first_err(errb, "pa_compiler: ")
        rows[layer_key] = dict(layer=layer_key, path=info["path"], rc=rc,
                               accepted=asm, ms=ms, first_error=msg,
                               asm=(out if asm else ""),
                               asm_sha=(sha16(read_text(out)) if asm else ""))
        say("  canonical %-12s rc=%-2d %6d ms %s" % (layer_key, rc, ms,
                                                     msg[:80] if msg else "ACCEPT"))
    return rows



def find_rt_o(stage0):
    cands = [os.path.join(os.path.dirname(stage0), "rt.o"),
             os.path.join(ROOT, "build", "lead", "rt.o")]
    for c in cands:
        if os.path.isfile(c):
            return c
    return ""


def emit_layer_asm(layer_key, compiler, stage0, pc, manifest, work):
    info = manifest["layers"][layer_key]
    sdir = os.path.join(work, "stage1", compiler, layer_key)
    os.makedirs(sdir, exist_ok=True)
    spath = os.path.join(sdir, "layer.s")
    if os.path.exists(spath):
        os.remove(spath)
    t0 = time.time()
    if compiler == "pa_compiler":
        rc, outb, errb = run_bytes([pc, info["path"], spath, "--mode=canonical"], timeout=600)
        msg = "" if rc == 0 else first_err(errb, "pa_compiler: ")
        src_desc = "pa_compiler canonical"
    else:
        rc, outb, errb = run_bytes([stage0, "asm", "-O0", info["path"]], timeout=600)
        if rc == 0 and outb:
            with open(spath, "wb") as f:
                f.write(outb)
        msg = "" if rc == 0 else first_err(errb)
        src_desc = "stage0 asm -O0"
    ms = int((time.time() - t0) * 1000)
    return dict(rc=rc, ms=ms, error=msg, src_desc=src_desc, asm=spath,
                asm_ok=(rc == 0 and os.path.exists(spath)),
                asm_sha=(sha16(read_text(spath)) if os.path.exists(spath) else ""))


def link_asm(spath, binpath, rt_o):
    if os.path.exists(binpath):
        os.remove(binpath)
    t0 = time.time()
    rc, outb, errb = run_bytes(["cc", "-O0", "-o", binpath, spath, rt_o,
                                "-lm", "-lpthread", "-ldl"], timeout=600)
    ms = int((time.time() - t0) * 1000)
    return dict(rc=rc, ms=ms, error=first_err(errb),
                ok=(rc == 0 and os.path.exists(binpath)))


def hook_layer(layer_key, compiler, stage0, pc, manifest, work, baseline, limit, jobs):
    info = manifest["layers"][layer_key]
    res = dict(layer=layer_key, compiler=compiler, triggered=True, ok=False,
               stage="emit", error="", emit_rc=None, emit_ms=0, emit_sha="",
               link_rc=None, link_ms=0, bin="", milestones=collections.OrderedDict(),
               fails=[])
    emit = emit_layer_asm(layer_key, compiler, stage0, pc, manifest, work)
    res.update(emit_rc=emit["rc"], emit_ms=emit["ms"], emit_sha=emit["asm_sha"],
               src_desc=emit["src_desc"], emit_error=emit["error"])
    if not emit["asm_ok"]:
        res["error"] = emit["error"] or ("emit rc=" + str(emit["rc"]))
        return res
    rt_o = find_rt_o(stage0)
    if not rt_o:
        res["stage"] = "rt"
        res["error"] = "rt.o not found next to stage0 (build/lead/rt.o)"
        return res
    binpath = os.path.join(os.path.dirname(emit["asm"]), "layer.bin")
    link = link_asm(emit["asm"], binpath, rt_o)
    res.update(link_rc=link["rc"], link_ms=link["ms"], bin=binpath)
    if not link["ok"]:
        res["stage"] = "link"
        res["error"] = link["error"] or ("link rc=" + str(link["rc"]))
        return res
    modes = layer_modes(layer_key)
    counts = collections.OrderedDict()
    for (mode, _prefix) in modes:
        counts[mode] = dict(ref=0, ok=0, bad=0, run_err=0,
                            base_ok=0, base_bad=0, base_ref=0)
    ref_modes = layer_ref_modes()

    def one(path):
        rel = os.path.relpath(path, ROOT)
        refs = check_stage0_refs(stage0, path, ref_modes)
        rows = []
        for (mode, prefix) in modes:
            meta = MODE_META[mode]
            argv = [binpath] + list(prefix) + [path]
            crc, cout, cerr = run_bytes(argv, timeout=180)
            rrc, rout = refs[meta["ref"]]
            ref_ok = True if meta["ref"] == "check" else (rrc == 0)
            row = dict(file=rel, mode=mode, stage_rc=crc,
                       stage_err=first_err(cerr), ref_ok=ref_ok,
                       stage_match=(ref_ok and check_match(meta, crc, cout, rrc, rout)),
                       base_match=False)
            if meta["semantic"]:
                brow = baseline["layers"][layer_key][mode]
                row["base_match"] = (row["ref_ok"] and brow["bad"] == 0 and row["stage_match"])
                row["base_count"] = row["ref_ok"]
            else:
                base_exe = os.path.join(work, "bin", layer_key)
                brc, bout, berr = run_bytes([base_exe] + list(prefix) + [path], timeout=180)
                row["base_match"] = (crc == 0 and crc == brc and cout == bout)
                row["base_count"] = True
            rows.append(row)
        return rel, rows

    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for rel, rows in ex.map(one, corpus_files(limit)):
            for row in rows:
                c = counts[row["mode"]]
                if row["base_count"]:
                    c["base_ref"] += 1
                    if row["base_match"]:
                        c["base_ok"] += 1
                    else:
                        c["base_bad"] += 1
                        if len(res["fails"]) < 12:
                            res["fails"].append(dict(file=rel, mode=row["mode"],
                                                     kind="vs_baseline", rc=row["stage_rc"],
                                                     error=row["stage_err"]))
                if row["ref_ok"]:
                    c["ref"] += 1
                    if row["stage_match"]:
                        c["ok"] += 1
                    else:
                        c["bad"] += 1
                        if row["stage_rc"] != 0:
                            c["run_err"] += 1
                        if len(res["fails"]) < 12 and MODE_META[row["mode"]]["semantic"]:
                            res["fails"].append(dict(file=rel, mode=row["mode"],
                                                     kind="vs_stage0", rc=row["stage_rc"],
                                                     error=row["stage_err"]))
    layer_ok = True
    for (mode, _prefix) in modes:
        meta = MODE_META[mode]
        c = counts[mode]
        good = (c["base_bad"] == 0)
        if meta["semantic"]:
            good = good and c["ref"] > 0 and c["bad"] == 0
        res["milestones"][mode] = dict(
            mode=mode, milestone=good, semantic=bool(meta["semantic"]),
            vs_baseline=dict(ref=c["base_ref"], ok=c["base_ok"], bad=c["base_bad"]),
            vs_stage0=dict(ref=c["ref"], ok=c["ok"], bad=c["bad"],
                           run_err=c["run_err"]))
        layer_ok = layer_ok and good
    res["ok"] = layer_ok
    res["stage"] = "done"
    return res



CHECK_DIFF_DIRS = [("tests/run", True), ("tests/fail", False), ("tests/strict", False)]


def check_diff_extended(stage0, l4_exe, limit, jobs, prefix=None):
    """tests/run + tests/fail + tests/strict: compare rc class + first error line number.

    typecheck implements only a subset and conservatively accepts unmodeled semantics, so
    false-negatives on the reject corpus are expected and counted separately (same meaning as
    fp/fn in selfhost_check_diff.sh); positive cases must all match.
    """
    files = []
    for d, is_pos in CHECK_DIFF_DIRS:
        for f in sorted(glob.glob(os.path.join(ROOT, d, "*.py"))):
            files.append((f, os.path.relpath(f, ROOT), is_pos))
    if limit and limit > 0:
        files = files[:limit]

    def one(item):
        path, rel, is_pos = item
        grc, gout = stage0_check_ref(stage0, path)
        argv = [l4_exe] + list(prefix or []) + [path]
        rc, out, err = run_bytes(argv, timeout=180)
        return dict(file=rel, is_pos=is_pos, gold_rc=grc, our_rc=rc,
                    match=check_match(MODE_META["check"], rc, out, grc, gout),
                    gold=gout.decode("utf-8", "replace").strip(),
                    ours=out.decode("utf-8", "replace").strip(),
                    error=first_err(err))

    counts = collections.OrderedDict(
        checked=0, agree=0, pos_ok=0, pos_tot=0, neg_ok=0, neg_tot=0,
        line_ok=0, line_tot=0, fp=0, fn=0)
    fails = dict(fp=[], fn=[], line=[])
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for row in ex.map(one, files):
            counts["checked"] += 1
            if row["match"]:
                counts["agree"] += 1
            if row["is_pos"]:
                counts["pos_tot"] += 1
                if row["gold_rc"] == 0 and row["our_rc"] == 0:
                    counts["pos_ok"] += 1
            if row["gold_rc"] != 0:
                counts["neg_tot"] += 1
                if row["our_rc"] != 0:
                    counts["neg_ok"] += 1
            if row["gold_rc"] != 0 and row["our_rc"] != 0:
                counts["line_tot"] += 1
                gl = row["gold"].split("line=")[-1] if "line=" in row["gold"] else ""
                ol = row["ours"].split("line=")[-1] if "line=" in row["ours"] else ""
                if gl == ol:
                    counts["line_ok"] += 1
                elif len(fails["line"]) < 12:
                    fails["line"].append(dict(file=row["file"], gold=row["gold"],
                                              ours=row["ours"]))
            if row["gold_rc"] == 0 and row["our_rc"] != 0:
                counts["fp"] += 1
                if len(fails["fp"]) < 20:
                    fails["fp"].append(dict(file=row["file"], ours=row["ours"]))
            elif row["gold_rc"] != 0 and row["our_rc"] == 0:
                counts["fn"] += 1
                if len(fails["fn"]) < 20:
                    fails["fn"].append(dict(file=row["file"], gold=row["gold"]))
    total = counts["checked"]
    counts["rate"] = (counts["agree"] * 100.0 / total) if total else 0.0
    return dict(files=len(files), counts=counts, fails=fails,
                dirs=[dict(dir=d, pos=p) for d, p in CHECK_DIFF_DIRS])



# Match the simplified -O0 contract env used by selfhost_asm_diff.sh.
STAGE0_CONTRACT_ENV = collections.OrderedDict([
    ("PYADAMAS_NO_RA", "1"),
    ("PYADAMAS_FWD_TEMP", "0"),
    ("PYADAMAS_SLOT_FWD", "0"),
    ("PYADAMAS_FWD_GLOBAL", "0"),
    ("PYADAMAS_CALL_LEA", "0"),
    ("PYADAMAS_INT_TESTFUSE", "0"),
    ("PYADAMAS_STG_FWD", "0"),
    ("PYADAMAS_LEN_CMP", "0"),
    ("PYADAMAS_IDX_FAST", "0"),
    ("PYADAMAS_RA_SLOTALIAS", "0"),
    ("PYADAMAS_EXIT_DEC_ELIDE", "0"),
    ("PYADAMAS_STR_INT_INLINE", "1"),
    ("PYADAMAS_I2S_RANGE", "0"),
    # Disable runtime type tags so the reference and emitted artifacts use the same ABI.
    ("PYADAMAS_TYPE_TAGS", "0"),
])


def stage0_contract_env():
    env = dict(os.environ)
    for k, v in STAGE0_CONTRACT_ENV.items():
        env[k] = v
    return env


def canon_corpus_files(limit):
    files = sorted(glob.glob(os.path.join(ROOT, "tests", "compiler", "asm_cases", "*.py")))
    if limit and limit > 0:
        files = files[:limit]
    return files


def text_to_bytes(text):
    return text.encode("utf-8", "surrogateescape")


def read_file_bytes(path):
    """Read as bytes: canonical IR/asm may contain raw CR (reference Constant::quote does not escape it);
    text-mode reads rewrite it via universal newlines, so compare byte-for-byte."""
    with open(path, "rb") as f:
        return f.read()


def l5_canonical_baseline(stage0, l5_exe, work, limit, jobs):
    """L5 baseline: the whole compiler built by the reference compiler (26.7k-line splice) runs the
    full canonical chain and is compared byte-for-byte with the reference `ir -O0` / `asm -O0`
    (same behavior as selfhost_asm_diff.sh --canonical)."""
    files = canon_corpus_files(limit)
    cdir = os.path.join(work, "l5canon")
    os.makedirs(cdir, exist_ok=True)
    env = stage0_contract_env()
    # Enable .ir output explicitly for baseline diffs (disabled by default).
    env["CANON_IR_TEXT"] = "1"

    def one(item):
        i, path = item
        rel = os.path.relpath(path, ROOT)
        rrc, rout, rerr = run_bytes([stage0, "ir", "-O0", path], timeout=180, env=env)
        arc, aout, aerr = run_bytes([stage0, "asm", "-O0", path], timeout=180, env=env)
        sdir = os.path.join(cdir, "c%04d" % i)
        os.makedirs(sdir, exist_ok=True)
        s = os.path.join(sdir, "out.s")
        for p in (s, s + ".ir"):
            if os.path.exists(p):
                os.remove(p)
        crc, cout, cerr = run_bytes([l5_exe, "canonical", path, s], timeout=180, env=env)
        row = dict(file=rel, ref_ok=(rrc == 0 and arc == 0), rc=crc,
                   accepted=(crc == 0), ir_ok=False, asm_ok=False,
                   error=first_err(cerr))
        if row["accepted"] and row["ref_ok"]:
            irpath = s + ".ir"
            if os.path.exists(irpath):
                row["ir_ok"] = (read_file_bytes(irpath) == rout)
            if os.path.exists(s):
                row["asm_ok"] = (read_file_bytes(s) == aout)
        return row

    counts = dict(files=len(files), ref_ok=0, accepted=0, ir_ok=0, asm_ok=0,
                  rejected=0, ir_bad=0, asm_bad=0)
    fails = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=jobs) as ex:
        for row in ex.map(one, list(enumerate(files))):
            if row["ref_ok"]:
                counts["ref_ok"] += 1
            else:
                continue
            if not row["accepted"]:
                counts["rejected"] += 1
                if len(fails) < 12:
                    fails.append(dict(file=row["file"], kind="reject",
                                      error=row["error"]))
                continue
            counts["accepted"] += 1
            if row["ir_ok"]:
                counts["ir_ok"] += 1
            else:
                counts["ir_bad"] += 1
                if len(fails) < 12:
                    fails.append(dict(file=row["file"], kind="ir"))
                continue
            if row["asm_ok"]:
                counts["asm_ok"] += 1
            else:
                counts["asm_bad"] += 1
                if len(fails) < 12:
                    fails.append(dict(file=row["file"], kind="asm"))
    counts["baseline_ok"] = (counts["ref_ok"] == counts["files"] and
                              counts["asm_ok"] == counts["files"])
    return dict(schema="r40-l5-canonical/1", dir=os.path.dirname(files[0]) if files else "",
                counts=counts, fails=fails)


def l5_acceptance_summary(base, l5):
    """L5 full acceptance summary: tokens/ast/check (tests/run) + canonical IR/asm (asm_cases)
    + check_diff (tests/run+fail+strict). Included only when the data exists; ok=True only if all pass_.

    Criteria (consistent with other stage1 layers plus extensions):
      * tokens/ast/check: bad == 0 and ref > 0 (5 reference self-failures in ast are excluded via ref);
      * canonical ir/asm: ir_ok/asm_ok == ref_ok (cases where reference ir/asm both succeed);
      * check_diff: agree == checked and fp == 0 (fn is the expected conservative acceptance of the
        typecheck subset, not counted; same meaning as tools/selfhost_check_diff.sh).
    """
    gates = collections.OrderedDict()
    l5base = ((base or {}).get("layers") or {}).get("L5_full") or {}
    for mode in L5_PROBE_MODES:
        c = l5base.get(mode)
        if not c:
            continue
        gate_name = "check" if mode == "check_probe" else mode
        gates[gate_name] = dict(ok=c["ok"], ref=c["ref"], bad=c["bad"],
                                pass_=(c["bad"] == 0 and c["ref"] > 0))
    canon = (l5 or {}).get("counts") or {}
    if canon:
        gates["ir"] = dict(ok=canon.get("ir_ok", 0), ref=canon.get("ref_ok", 0),
                           bad=canon.get("ir_bad", 0),
                           pass_=(canon.get("ref_ok", 0) > 0 and
                                  canon.get("ir_ok", 0) == canon.get("ref_ok", 0)))
        gates["asm"] = dict(ok=canon.get("asm_ok", 0), ref=canon.get("ref_ok", 0),
                            bad=canon.get("asm_bad", 0),
                            pass_=(canon.get("ref_ok", 0) > 0 and
                                   canon.get("asm_ok", 0) == canon.get("ref_ok", 0)))
    cd = ((l5 or {}).get("check_diff") or {}).get("counts") or {}
    if cd:
        gates["check_diff"] = dict(
            ok=cd.get("agree", 0), ref=cd.get("checked", 0),
            bad=cd.get("checked", 0) - cd.get("agree", 0),
            fp=cd.get("fp", 0), fn=cd.get("fn", 0),
            pass_=(cd.get("checked", 0) > 0 and
                   cd.get("agree", 0) == cd.get("checked", 0) and
                   cd.get("fp", 1) == 0))
    ok = bool(gates) and all(g["pass_"] for g in gates.values())
    return dict(schema="r41-l5-acceptance/1", ok=ok, gates=gates)


def say_l5_acceptance(acc, indent="  "):
    """Print L5 full gates line by line (check/ir/asm, one behavior per line)."""
    for name, g in acc["gates"].items():
        extra = ""
        if name == "check_diff":
            extra = " fp=" + str(g.get("fp", 0)) + " fn=" + str(g.get("fn", 0))
        say(indent + "%-10s %d/%d%s %s" % (name, g["ok"], g["ref"], extra,
                                            "OK" if g["pass_"] else "FAIL"))
    say(indent + "all_ok = " + str(acc["ok"]))


def load_l4_gaps_module():
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import selfhost_l4_gaps
        return selfhost_l4_gaps
    except Exception:
        return None



def load_probe_module():
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        import selfhost_stage1_probe as probe
        return probe
    except Exception:
        return None


def gids_for_message(msg, probe):
    if probe is None or not msg:
        return []
    gids = []
    for sub, key in probe.SYMPTOMS:
        if sub in msg:
            for gid, feat in probe.FEATURES.items():
                if key in feat["counters"] and gid not in gids:
                    gids.append(gid)
    return sorted(gids)


def g_census_counts(manifest, probe):
    if probe is None:
        return collections.OrderedDict()
    out = collections.OrderedDict()
    for layer_key in LAYERS:
        info = manifest["layers"][layer_key]
        try:
            census = probe.Census()
            counts, first = census.analyze(info["path"])
        except Exception:
            counts, first = {}, {}
        row = collections.OrderedDict()
        for gid, feat in probe.FEATURES.items():
            total = 0
            loc = None
            for key in feat["counters"]:
                n = counts.get(key, 0)
                total += n
                if n and loc is None:
                    loc = first.get(key)
            row[gid] = dict(count=total, first_line=loc)
        out[layer_key] = row
    return out


def run_g_cases(probe, pc, work):
    if probe is None or not pc:
        return collections.OrderedDict(), []
    cdir = os.path.join(work, "gcases")
    os.makedirs(cdir, exist_ok=True)
    rows = []
    for case in probe.CASES:
        path = os.path.join(cdir, case["name"] + ".py")
        write_text(path, case["code"])
        out = os.path.join(cdir, case["name"] + ".s")
        if os.path.exists(out):
            os.remove(out)
        rc, outb, errb = run_bytes([pc, path, out, "--mode=canonical"], timeout=300)
        rows.append(dict(name=case["name"], cat=case["cat"], feat=case["feat"],
                         desc=case["desc"], accepted=(rc == 0), rc=rc,
                         first_error=(first_err(errb, "pa_compiler: ") if rc != 0 else "")))
    status = collections.OrderedDict()
    for gid, feat in probe.FEATURES.items():
        cases = [r for r in rows if r["feat"] == gid]
        accepted = sum(1 for r in cases if r["accepted"])
        if not cases:
            st = "N/A"
        elif accepted == len(cases):
            st = "已支持"
        else:
            st = "缺"
        status[gid] = dict(title=feat["title"], cases=len(cases),
                           accepted=accepted, status=st)
    return status, rows


def layer_blockers(attempts, probe):
    out = collections.OrderedDict()
    for layer_key, row in attempts.items():
        out[layer_key] = dict(first_error=row["first_error"],
                              gids=gids_for_message(row["first_error"], probe))
    return out



def md_table(headers, rows):
    out = ["| " + " | ".join(str(h) for h in headers) + " |",
           "|" + "|".join(["---"] * len(headers)) + "|"]
    for r in rows:
        out.append("| " + " | ".join(str(c) for c in r) + " |")
    return out


def build_markdown(summary):
    lines = []
    lines.append("# stage1 前端拼接验收（tools/selfhost_stage1_frontend.sh）")
    lines.append("")
    lines.append("> 生成时间：" + summary["generated_at"] + "；stage0：" +
                 summary["stage0"]["version"] + "（" + summary["stage0"]["path"] + "）")
    lines.append("> repo：" + summary["git"]["branch"] + " @ " + summary["git"]["head"][:12] +
                 "；work：" + summary["work"])
    lines.append("")
    lines.append("## 0. 结论（先看这个）")
    lines.append("")
    base = summary["baseline"]
    lines.append("| 口径 | 结果 |")
    lines.append("|---|---|")
    for layer_key in LAYERS:
        parts = []
        for (mode, _p) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            parts.append(mode + " " + str(c["ok"]) + "/" + str(c["ref"]))
        lines.append("| stage0 基线 " + layer_key + " | " + "；".join(parts) + " |")
    lines.append("| 拼合校验（AST+token 双校验 / L3 顶层重名） | " +
                 ("全部通过" if summary["splice"]["validations_ok"] else "失败") + "；L3 dup=" +
                 repr(summary["splice"]["l3_dup_tops"]) + " |")
    l5lay = summary["layers"]["L5_full"]
    l5dedupe = l5lay.get("dedupe") or []
    lines.append("| L5 拆分边界重复绑定去重（R41） | " + str(len(l5dedupe)) + " 组（" +
                 (", ".join([r["name"] for r in l5dedupe]) or "无") +
                 "）；L5 dup_tops=" + repr(l5lay["dup_tops"]) + " |")
    l5acc = (summary.get("l5") or {}).get("acceptance") or {}
    if l5acc:
        gate_txt = []
        for name, g in l5acc.get("gates", {}).items():
            gate_txt.append(name + " " + str(g["ok"]) + "/" + str(g["ref"]) +
                            ("" if g["pass_"] else "(FAIL)"))
        lines.append("| L5 全口径（tokens/ast/check + ir/asm" +
                     (" + check_diff" if "check_diff" in (l5acc.get("gates") or {}) else "") +
                     "） | all_ok=" + str(l5acc.get("ok", False)) + "；" +
                     "；".join(gate_txt) + " |")
    acc_parts = []
    for layer_key in LAYERS:
        row = summary["pa_compiler"]["attempts"].get(layer_key, {})
        if row and not row.get("accepted"):
            acc_parts.append(layer_key.split("_")[0] + "=" +
                             (row.get("first_error") or "-"))
    lines.append("| pa_compiler canonical 分层接受 | " +
                 str(summary["pa_compiler"]["accepted"]) + "/" + str(len(LAYERS)) +
                 "（" + ("；".join(acc_parts) if acc_parts else "全部接受") + "） |")
    lines.append("| main 重名口径 | " + summary["mains"] +
                 ("（裁入口尾；第 4 个重名 main 由此消除）" if summary["mains"] == "drop"
                  else "（入口 main 改名 main_tok/main_psr，验证改名器）") + " |")
    target = summary["stage1"]["tail"].get("target", "L4_typecheck")
    lines.append("| stage1-frontend 达成（" + target + "） | " +
                 ("是" if summary["stage1"]["achieved"]
                  else "否（" + target + " 未被接受或产物对拍未 100%）") + " |")
    lines.append("")
    lines.append("## 1. 分层拼合与确定性改名")
    lines.append("")
    lines.append("| 层 | 模块 | 行数 | 顶层名 | 重名 | stage0 build |")
    lines.append("|---|---|---|---|---|---|")
    for layer_key in LAYERS:
        lay = summary["layers"][layer_key]
        build = summary["baseline"]["builds"].get(layer_key, {})
        mods = "+".join([m["file"] for m in lay["modules"]])
        lines.append("| " + layer_key + " | " + mods + " | " + str(lay["lines"]) + " | " +
                     str(lay["top_count"]) + " | " + repr(lay["dup_tops"]) + " | " +
                     str(build.get("ms", "?")) + " ms |")
    lines.append("")
    lines.append("### 1.1 4 个顶层重名与解法")
    lines.append("")
    lines.append("> 第 4 个重名 `main`：默认由入口尾裁剪消除（§1.2）；")
    lines.append("> `--mains keep` 时改为确定性改名（main_tok / main_psr），AST+token 双校验与全语料对拍同样通过。")
    lines.append("| 层 | 模块 | 原名 | 最终名 | 类别 | 行 |")
    lines.append("|---|---|---|---|---|---|")
    any_rename = False
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            for r in m["rename"]:
                any_rename = True
                lines.append("| " + layer_key + " | " + m["file"] + " | " + r["old"] + " | " +
                             r["new"] + " | " + r["kind"] + " | " + str(r["line"]) + " |")
    if not any_rename:
        lines.append("| - | - | - | - | - | - |")
    lines.append("")
    lines.append("### 1.2 入口尾裁剪 / 同层 from-import 去除")
    lines.append("")
    lines.append("| 层 | 模块 | 入口尾 | 裁掉行 | 去除 import |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            trim = m["trim"]
            trim_txt = "-"
            if trim:
                trim_txt = trim["mode"] + " (line " + str(trim["start_line"]) + ")"
            drop = ",".join([i["module"] + ":" + str(i["line"]) for i in m["stripped_imports"]]) or "-"
            lines.append("| " + layer_key + " | " + m["file"] + " | " + trim_txt + " | " +
                         str(m["orig_lines"] - m["lines"]) + " | " + drop + " |")
    lines.append("")
    lines.append("### 1.3 改名校验（AST 反变换 + token 序列归一化）")
    lines.append("")
    lines.append("| 层 | 模块 | 改名数 | AST | token |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        for m in summary["layers"][layer_key]["modules"]:
            v = m["validation"]
            lines.append("| " + layer_key + " | " + m["file"] + " | " + str(v["renamed"]) + " | " +
                         ("OK" if v["ast_ok"] else "FAIL") + " | " +
                         ("OK" if v["token_ok"] else "FAIL") + " |")
    lines.append("")
    lines.append("### 1.4 L5 拆分边界重复绑定去重（R41）")
    lines.append("")
    lines.append("> R39 拆分在段边界复制了共享 helper（u_utf8/unsup/head_args/grp/maybe_grp/")
    lines.append("> EXC_TYPE_NAMES）。原拼接依赖「后定义覆盖」（只有最后一份可见）；pa 编译器")
    lines.append("> 不建模重名（lower_stmt.gen_funcdef 报 `function index order mismatch`），故拼接期")
    lines.append("> 确定性删除被覆盖的死绑定。判定：仅删「后定义覆盖 + 加载期从未读取 + 求值无副作用」")
    lines.append("> 的绑定，保留最后一份（原语义）；删除后 AST 与期望 AST 逐节点自校验。")
    lines.append("")
    lines.append("| 层 | 名字 | 类别 | 丢弃位置 | 保留位置 | 同 AST | alpha 等价 | 仅字面量差 |")
    lines.append("|---|---|---|---|---|---|---|---|")
    any_dedupe = False
    for layer_key in LAYERS:
        for rec in summary["layers"][layer_key].get("dedupe") or []:
            any_dedupe = True
            lines.append("| " + layer_key + " | " + rec["name"] + " | " + rec["loser_kind"] +
                         " | " + rec["dropped_file"] + ":" + str(rec["dropped_line"]) +
                         " | " + rec["winner_file"] + ":" + str(rec["winner_line"]) + " | " +
                         ("是" if rec["same_ast"] else "否") + " | " +
                         ("是" if rec["alpha_equivalent"] else "-") + " | " +
                         ("是" if rec.get("literal_only") else "-") + " |")
    if not any_dedupe:
        lines.append("| - | - | - | - | - | - | - | - |")
    lines.append("")
    lines.append("## 2. stage0 基线（tests/run 全语料，逐字节）")
    lines.append("")
    lines.append("| 层:模式 | ref | ok/same | bad | run_err | 预期 |")
    lines.append("|---|---|---|---|---|---|")
    for layer_key in LAYERS:
        for (mode, _p) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            meta = MODE_META[mode]
            expected = "必须 100%" if meta["semantic"] else "裸 ast：desugar-scope 差异预期"
            lines.append("| " + layer_key + ":" + mode + " | " + str(c["ref"]) + " | " +
                         str(c["ok"]) + "/" + str(c["same"]) + " | " + str(c["bad"]) + " | " +
                         str(c["run_err"]) + " | " + expected + " |")
    if base["fails"]:
        lines.append("")
        lines.append("前若干失败：" )
        for f in base["fails"][:8]:
            lines.append("- " + f["file"] + " " + f["layer"] + ":" + f["mode"] + " rc=" +
                         str(f["rc"]) + " " + f["error"])
    lines.append("")
    cd = summary.get("check_diff") or {}
    cdc = cd.get("counts") or {}
    if cdc:
        lines.append("## 2b. L4 check 扩展语料差分（口径 = tools/selfhost_check_diff.sh）")
        lines.append("")
        lines.append("语料：tests/run（正例）+ tests/fail + tests/strict（反例）；"
                     "比 rc 类别 + 首条 error 行号（不逐字节比诊断文本）。")
        lines.append("")
        lines.append("| checked | agree | pos | neg | line | fp | fn |")
        lines.append("|---|---|---|---|---|---|---|")
        lines.append("| " + str(cdc.get("checked", 0)) + " | " +
                     str(cdc.get("agree", 0)) + " (" +
                     ("%.1f%%" % cdc.get("rate", 0.0)) + ") | " +
                     str(cdc.get("pos_ok", 0)) + "/" + str(cdc.get("pos_tot", 0)) + " | " +
                     str(cdc.get("neg_ok", 0)) + "/" + str(cdc.get("neg_tot", 0)) + " | " +
                     str(cdc.get("line_ok", 0)) + "/" + str(cdc.get("line_tot", 0)) + " | " +
                     str(cdc.get("fp", 0)) + " | " + str(cdc.get("fn", 0)) + " |")
        lines.append("")
        lines.append("> typecheck 只实现子集、未建模语义保守放行，反例 false-negative 属预期；"
                     "正例 false-positive 必须为 0。")
        lines.append("")
    l5s = summary.get("l5") or {}
    lines.append("## 2c. L5（整个编译器）全口径基线（R41 验收钩子）")
    lines.append("")
    if not l5s.get("available"):
        lines.append("未跑（--no-l5 或 L5 未构建）。")
        lines.append("")
    else:
        lc5 = l5s["counts"]
        lines.append("| 口径 | 结果 |")
        lines.append("|---|---|")
        for mode in L5_PROBE_MODES:
            c = base["layers"]["L5_full"][mode]
            label = "check" if mode == "check_probe" else mode
            lines.append("| L5 " + label + "（tests/run，逐字节） | " + str(c["ok"]) +
                         "/" + str(c["ref"]) +
                         ("（100%）" if c["bad"] == 0 else "；bad=" + str(c["bad"])) +
                         " |")
        lines.append("| L5 canonical（tests/compiler/asm_cases） | ref_ok=" +
                     str(lc5["ref_ok"]) + "/" + str(lc5["files"]) +
                     "；accepted=" + str(lc5["accepted"]) + "；ir=" + str(lc5["ir_ok"]) +
                     "；asm=" + str(lc5["asm_ok"]) + " |")
        if l5s.get("check_diff"):
            cd5 = l5s["check_diff"]["counts"]
            lines.append("| L5 check_diff（tests/run+fail+strict） | checked=" +
                         str(cd5["checked"]) + "；agree=" + str(cd5["agree"]) +
                         "；fp=" + str(cd5["fp"]) + "；fn=" + str(cd5["fn"]) + " |")
        acc5 = l5s.get("acceptance") or {}
        if acc5:
            lines.append("")
            lines.append("全口径 gates（tokens/ast/check + ir/asm" +
                         (" + check_diff" if "check_diff" in (acc5.get("gates") or {})
                          else "") + "）：")
            lines.append("")
            for name, g in acc5.get("gates", {}).items():
                extra = ""
                if name == "check_diff":
                    extra = " fp=" + str(g.get("fp", 0)) + " fn=" + str(g.get("fn", 0))
                lines.append("- " + name + "：" + str(g["ok"]) + "/" + str(g["ref"]) +
                             extra + (" OK" if g["pass_"] else " FAIL"))
            lines.append("")
            lines.append("all_ok = " + str(acc5.get("ok", False)))
        lines.append("")
    lines.append("## 3. pa_compiler canonical 分层尝试")
    lines.append("")
    lines.append("| 层 | rc | 接受 | 首错 | 疑似 G |")
    lines.append("|---|---|---|---|---|")
    for layer_key in LAYERS:
        row = summary["pa_compiler"]["attempts"][layer_key]
        block = summary["g"]["blockers"].get(layer_key, {})
        lines.append("| " + layer_key + " | " + str(row["rc"]) + " | " +
                     ("是" if row["accepted"] else "否") + " | " + (row["first_error"] or "-") +
                     " | " + (",".join(block.get("gids", [])) or "-") + " |")
    lines.append("")
    lines.append("## 4. stage1 验收钩子（被接受层：产物 -> cc -> 全语料对拍）")
    lines.append("")
    if summary["stage1"]["hooks"]:
        for layer_key, h in summary["stage1"]["hooks"].items():
            lines.append("### " + layer_key + "（" + h.get("compiler", "?") + "）")
            lines.append("")
            if h["stage"] != "done":
                lines.append("- 失败于 " + h["stage"] + "：" + h.get("error", ""))
                continue
            lines.append("| 模式 | vs_baseline ok/bad | vs_stage0 ok/bad | 里程碑 |")
            lines.append("|---|---|---|---|")
            for mode, mm in h["milestones"].items():
                vb = mm["vs_baseline"]
                vs = mm["vs_stage0"]
                lines.append("| " + mode + " | " + str(vb["ok"]) + "/" + str(vb["bad"]) + " | " +
                             str(vs["ok"]) + "/" + str(vs["bad"]) + " | " +
                             ("达成" if mm["milestone"] else "未达成") + " |")
    else:
        lines.append("未触发：全部分层 canonical 均被拒绝（见 §3 首错与 §5 G 清单）。")
        lines.append("")
        lines.append("> 说明：pa_compiler 被接受后的 emit 分支当前未在真实层上触发（0/" +
                     str(len(LAYERS)) + "）；")
        lines.append("> 其下游 cc 链接 + 全语料对拍与 §4.1 自检共用同一代码路径（自检用 stage0 asm 代替 emit 源）。")
    lines.append("")
    sc = summary["stage1"]["hook_self_check"]
    if sc:
        lines.append("### 4.1 钩子自检（用 stage0 asm 代替 pa_compiler 产物，验证判定逻辑本身）")
        lines.append("")
        lines.append("| 层 | emit | link | vs_baseline | vs_stage0 | 里程碑 |")
        lines.append("|---|---|---|---|---|---|")
        for layer_key, h in sc.items():
            if h["stage"] != "done":
                lines.append("| " + layer_key + " | FAIL | - | - | - | - |")
                continue
            vb_ok = sum(mm["vs_baseline"]["ok"] for mm in h["milestones"].values())
            vb_bad = sum(mm["vs_baseline"]["bad"] for mm in h["milestones"].values())
            vs_ok = sum(mm["vs_stage0"]["ok"] for mm in h["milestones"].values())
            vs_bad = sum(mm["vs_stage0"]["bad"] for mm in h["milestones"].values())
            ms = all(mm["milestone"] for mm in h["milestones"].values())
            lines.append("| " + layer_key + " | ok | ok | " + str(vb_ok) + "/" + str(vb_bad) +
                         " | " + str(vs_ok) + "/" + str(vs_bad) + " | " +
                         ("达成" if ms else "未达成") + " |")
    lines.append("")
    lines.append("## 5. G 清单对接（G1..G20）")
    lines.append("")
    if not summary["g"]["available"]:
        lines.append("tools/selfhost_stage1_probe.py 不可用，跳过 G 清单对接。")
    else:
        lines.append("### 5.1 分层计数（拼合后交给 pa_compiler 的源；口径同 probe.Census）")
        lines.append("")
        rows = []
        probe_feats = summary["g"]["features"]
        for gid in probe_feats:
            row = [gid]
            for layer_key in LAYERS:
                row.append(str(summary["g"]["counts"][layer_key][gid]["count"]))
            row.append(probe_feats[gid]["title"][:48])
            rows.append(row)
        short = [layer_key.split("_")[0] for layer_key in LAYERS]
        lines.extend(md_table(["G"] + short + ["缺口"], rows))
        lines.append("")
        lines.append("### 5.2 最小 repro case 状态（canonical）")
        lines.append("")
        rows = []
        for gid, st in summary["g"]["status"].items():
            rows.append([gid, st["status"], str(st["accepted"]) + "/" + str(st["cases"]),
                         st["title"][:56]])
        lines.extend(md_table(["G", "状态", "case", "缺口"], rows))
        lines.append("")
        lines.append("### 5.3 层首错 -> G 清单（当前接受数 " +
                     str(summary["pa_compiler"]["accepted"]) + "/" + str(len(LAYERS)) + "）")
        lines.append("")
        rows = []
        for layer_key, block in summary["g"]["blockers"].items():
            rows.append([layer_key, block["first_error"] or "-",
                         ",".join(block["gids"]) or "-"])
        lines.extend(md_table(["层", "canonical 首错", "疑似缺口"], rows))
    lines.append("")
    l4g = summary.get("l4_gaps") or {}
    if l4g.get("available"):
        lines.append("## 5b. L4 typecheck 层缺口清单（typecheck.py 独有构造；最小 repro 实跑）")
        lines.append("")
        gsum = l4g["summary"]
        lines.append("L4 canonical 首错：" + (gsum.get("l4_first_error") or "-"))
        lines.append("")
        lines.append("最小 repro：%d 例；canonical 接受 %d，缺口 %d 项（%s）。" % (
            gsum["cases"], gsum["canon_ok"], gsum["gap_count"],
            "、".join(gsum["gap_items"]) if gsum["gap_items"] else "无"))
        lines.append("")
        lines.append("### 5b.1 typecheck.py 构造/注解/内建清单（频次）")
        lines.append("")
        rows = []
        for row in l4g["inventory"]:
            rows.append([row["key"], row["tc"], row["first_line"] or "-",
                         row["front"], "是" if row["new"] else ""])
        lines.extend(md_table(["构造/注解/内建", "typecheck.py 次数", "首行",
                               "L1-L3 次数", "typecheck 独有"], rows))
        lines.append("")
        lines.append("### 5b.2 最小 repro 状态（每项含当前首错与期望 IR 形态）")
        lines.append("")
        for row in l4g["cases"]:
            lines.append("#### " + row["name"] + "（" + row["cat"] + "；typecheck.py " +
                         str(row["tc_count"]) + " 次" +
                         ("，首行 " + str(row["tc_first"]) if row["tc_first"] else "") + "）")
            lines.append("")
            lines.append("- 说明：" + row["desc"])
            lines.append("- stage0：build=" + ("ok" if row["s0"] == 0 else "fail") +
                         "；pa_compiler canonical " +
                         ("接受" if row["canon"] == 0 else
                          "拒绝（首错 " + row["canon_err"] + "）") +
                         "；native " +
                         ("接受" if row["native"] == 0 else
                          "拒绝（首错 " + row["native_err"] + "）"))
            lines.append("- 期望 IR（stage0 ir -O0 实录片段）：" +
                         (row["ir_excerpt"] or "-"))
            lines.append("- 复现文件：" + row["path"])
            lines.append("")
    lines.append("")
    lines.append("## 6. 复现")
    lines.append("")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --work /tmp/s1 --keep")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --corpus-limit 30        # 快速")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --hook-self-check        # 验证判定钩子")
    lines.append("    bash tools/selfhost_stage1_frontend.sh --corpus-limit 0        # 全语料（含 L4 check 差分）")
    lines.append("    python3 tools/selfhost_l4_gaps.py                              # 单跑 L4 缺口清单")
    lines.append("    PYADAMAS_STAGE0=/path/to/pyadamas bash tools/selfhost_stage1_frontend.sh")
    lines.append("")
    lines.append("用时 %d ms（本机 Linux x86-64；时间随机器浮动）。" % summary["timings"]["total_ms"])
    lines.append("")
    lines.append("stage0 基线口径：L0 tokens / L2 ast / L3 tokens+ast / L4 tokens+check 必须 100%；")
    lines.append("L1 是裸 ast 层，desugar-scope 差异（probe 实测 53 例）为预期。L4 check 模式与")
    lines.append("stage0 check 比规范化 dump（rc 类别 + 首条 error 行号），口径同")
    lines.append("tools/selfhost_check_diff.sh。stage1 判定：层被 canonical 接受后自动")
    lines.append("emit -> cc 链接 -> 全语料对拍；语义模式要求 vs_stage0 与 vs_baseline 均 100%。")
    return NL.join(lines) + NL



def add_common_args(parser):
    parser.add_argument("--work", default="", help="work 目录（默认 mktemp）")
    parser.add_argument("--keep", action="store_true", help="保留 work（本脚本默认只生成不删除）")
    parser.add_argument("--mains", default="drop", choices=["drop", "keep"],
                        help="入口 main 处理：drop=裁尾（默认）；keep=改名（验证改名器）")
    parser.add_argument("--json", default="", help="额外写一份 JSON 到该路径")


def cmd_gen(args):
    work = args.work or tempfile.mkdtemp(prefix="splice-gen-")
    os.makedirs(work, exist_ok=True)
    cache = None if args.no_cache else RenameCache.from_env()
    layer_keys = ["L5_full"] if args.l5_only else None
    manifest, _internal = generate_all(work, args.mains, layer_keys=layer_keys,
                                       cache=cache, parallel_gen=args.parallel_layers)
    ok, why = validations_ok(manifest)
    say("# selfhost splice gen")
    say("work = " + work)
    if args.l5_only:
        say("layers = L5_full（--l5-only）")
    for layer_key in manifest["layers"]:
        lay = manifest["layers"][layer_key]
        say("  %-12s %5d 行 顶层名=%-3d dup=%-4s 去重=%-2d %s" % (
            layer_key, lay["lines"], lay["top_count"], repr(lay["dup_tops"]),
            len(lay.get("dedupe") or []), lay["path"]))
    for layer_key in manifest["layers"]:
        for rec in manifest["layers"][layer_key].get("dedupe") or []:
            say("  去重 %-12s %s: %s:%d -> 保留 %s:%d（same_ast=%s alpha=%s%s）" % (
                layer_key, rec["name"], rec["dropped_file"], rec["dropped_line"],
                rec["winner_file"], rec["winner_line"], rec["same_ast"],
                rec["alpha_equivalent"],
                ",literal_only" if rec.get("literal_only") else ""))
    if cache is not None:
        st = cache.stats()
        say("增量缓存: dir=%s rename(h=%d/m=%d/w=%d) prep(h=%d/m=%d/w=%d) errors=%d" % (
            st["dir"], st["hits"], st["misses"], st["writes"],
            st["prep_hits"], st["prep_misses"], st["prep_writes"], st["errors"]))
    if args.json:
        write_text(args.json, json.dumps(manifest, indent=1, ensure_ascii=False) + NL)
    say("manifest = " + os.path.join(work, "manifest.json"))
    if not ok:
        say("SPLICE VALIDATION FAILED: " + why)
        return 2
    dup_layers = [k for k, lay in manifest["layers"].items()
                  if lay["dup_tops"] and not lay.get("allow_dup_tops")]
    say("splice validation: AST+token 双校验通过，各层顶层重名 0" +
        ("" if not dup_layers else "；声明式保留重名的层: " + repr(dup_layers)))
    return 0


def cmd_l5base(args):
    """L5 baseline regression: reference compiler builds the L5 splice -> tokens/ast/check 100% (optional canonical IR/asm).

    This is the daily L5 regression entry point (faster than full stage1: builds only L5, skips L0-L4/pa_compiler).
    Exit codes: 0 = all gates (including --canonical/--check-diff when requested) pass; 1 = diff found; 2 = environment/splice failure.
    """
    t_start = time.time()
    work = args.work or tempfile.mkdtemp(prefix="l5-baseline-")
    os.makedirs(work, exist_ok=True)
    stage0 = resolve_stage0(args.stage0)
    if not os.access(stage0, os.X_OK):
        sys.stderr.write("splice: stage0 compiler not executable: " + stage0 + NL)
        return 2
    jobs = max(1, min(32, args.jobs))
    say("# L5 baseline regression（stage0 编 L5 -> tokens/ast/check 100%）")
    say("stage0 = " + stage0)
    say("work   = " + work)
    manifest, _internal = generate_all(work, args.mains)
    ok, why = validations_ok(manifest)
    lay = manifest["layers"]["L5_full"]
    say("L5 拼合件 %5d 行；顶层名 %d；dup_tops=%r；拆分边界去重 %d 组" % (
        lay["lines"], lay["top_count"], lay["dup_tops"],
        len(lay.get("dedupe") or [])))
    for rec in lay.get("dedupe") or []:
        say("  去重 %-12s %s:%d -> 保留 %s:%d（same_ast=%s alpha=%s%s）" % (
            rec["name"], rec["dropped_file"], rec["dropped_line"],
            rec["winner_file"], rec["winner_line"], rec["same_ast"],
            rec["alpha_equivalent"],
            ",literal_only" if rec.get("literal_only") else ""))
    if not ok:
        sys.stderr.write("splice: validation failed: " + why + NL)
        return 2
    exe = os.path.join(work, "bin", "L5_full")
    os.makedirs(os.path.dirname(exe), exist_ok=True)
    t0 = time.time()
    rc, out, err = run_bytes([stage0, "build", "-O2", "-o", exe, lay["path"]],
                             timeout=600)
    say("  build L5_full     rc=%-2d %6d ms" % (rc, int((time.time() - t0) * 1000)))
    if rc != 0:
        sys.stderr.write("splice: stage0 build failed for L5_full: " +
                         first_err(err) + NL)
        return 2
    bins = {"L5_full": dict(exe=exe, rc=rc, ms=0, error="")}
    base = baseline_corpus(stage0, bins, args.corpus_limit, jobs,
                           layers=["L5_full"])
    for (mode, _p) in layer_modes("L5_full"):
        c = base["layers"]["L5_full"][mode]
        say("  L5 %-7s ref=%-4d ok=%-4d bad=%-4d run_err=%-3d" % (
            mode, c["ref"], c["ok"], c["bad"], c["run_err"]))
    for f in base["fails"]:
        say("  FAIL " + f["file"] + " " + f["mode"] + " rc=" + str(f["rc"]) +
            " " + f["error"])
    l5 = dict(counts=None, check_diff=None)
    if args.canonical:
        say("  canonical（tests/compiler/asm_cases：IR/asm 逐字节）...")
        canon = l5_canonical_baseline(stage0, exe, work, args.corpus_limit, jobs)
        l5["counts"] = canon["counts"]
        lc = l5["counts"]
        say("  canonical cases=%-3d ref_ok=%-3d accepted=%-3d ir=%-3d asm=%-3d" % (
            lc["files"], lc["ref_ok"], lc["accepted"], lc["ir_ok"], lc["asm_ok"]))
        for f in canon["fails"]:
            say("  FAIL " + f["file"] + " " + f.get("kind", "") +
                (" " + f["error"] if f.get("error") else ""))
    if args.check_diff:
        say("  check_diff（tests/run + tests/fail + tests/strict）...")
        l5["check_diff"] = check_diff_extended(stage0, exe, args.corpus_limit,
                                               jobs, prefix=["check_probe"])
        cd = l5["check_diff"]["counts"]
        say("  check_diff checked=%-4d agree=%-4d (%5.1f%%) pos=%d/%d neg=%d/%d "
            "line=%d/%d fp=%d fn=%d" % (
                cd["checked"], cd["agree"], cd["rate"], cd["pos_ok"],
                cd["pos_tot"], cd["neg_ok"], cd["neg_tot"], cd["line_ok"],
                cd["line_tot"], cd["fp"], cd["fn"]))
    acc = l5_acceptance_summary(base, l5)
    say("")
    say("L5 全口径：")
    say_l5_acceptance(acc)
    summary = dict(
        schema="r41-l5-baseline/1",
        generated_at=iso_now(),
        argv=sys.argv,
        work=work,
        git=git_info(),
        stage0=dict(path=stage0, version=stage0_version(stage0)),
        mains=args.mains,
        splice=dict(validations_ok=ok, layer=lay),
        baseline=base,
        canonical=l5.get("counts"),
        check_diff=l5.get("check_diff"),
        acceptance=acc,
        timings=dict(total_ms=int((time.time() - t_start) * 1000)),
    )
    spath = os.path.join(work, "l5_baseline.json")
    write_text(spath, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    if args.json:
        write_text(args.json, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    passed = base["baseline_ok"] and acc["ok"]
    say("")
    say("结果: " + ("PASS" if passed else "FAIL") +
        "（L5 tokens/ast/check 100%" +
        ("；canonical IR/asm 100%" if args.canonical else "") +
        ("；check_diff fp=0" if args.check_diff else "") + "）")
    say("总结: " + spath)
    say("用时: %d ms" % summary["timings"]["total_ms"])
    return 0 if passed else 1


def cmd_stage1(args):
    t_start = time.time()
    work = args.work or tempfile.mkdtemp(prefix="stage1-frontend-")
    os.makedirs(work, exist_ok=True)
    stage0 = resolve_stage0(args.stage0)
    if not os.access(stage0, os.X_OK):
        sys.stderr.write("splice: stage0 compiler not executable: " + stage0 + NL)
        return 2
    jobs = max(1, min(32, args.jobs))
    say("# stage1 frontend splice acceptance")
    say("stage0 = " + stage0)
    say("work   = " + work)
    manifest, _internal = generate_all(work, args.mains)
    ok, why = validations_ok(manifest)
    if not ok:
        sys.stderr.write("splice: validation failed: " + why + NL)
        return 2
    l3 = manifest["layers"]["L3_full"]
    say("")
    say("## 1. 分层拼合（amalgamation）")
    for layer_key in LAYERS:
        lay = manifest["layers"][layer_key]
        say("  %-12s %5d 行 顶层名=%-3d dup=%s" % (
            layer_key, lay["lines"], lay["top_count"], repr(lay["dup_tops"])))
    renames = []
    for layer_key in LAYERS:
        for m in manifest["layers"][layer_key]["modules"]:
            for r in m["rename"]:
                renames.append(layer_key + "/" + m["file"] + " " + r["old"] + " -> " + r["new"])
    say("  改名: " + (", ".join(renames) if renames else "无"))
    say("  AST+token 双校验: 全部通过；L3 顶层重名: " +
        ("无" if not l3["dup_tops"] else repr(l3["dup_tops"])))
    say("")
    say("## 2. stage0 基线构建")
    bins = build_layers(stage0, work, manifest)
    bad_build = [k for k, v in bins.items() if v["rc"] != 0]
    if bad_build:
        for k in bad_build:
            sys.stderr.write("splice: stage0 build failed for " + k + ": " +
                             bins[k]["error"][:400] + NL)
        return 2
    say("")
    say("## 3. stage0 基线 tokens/ast/check 对拍（tests/run，limit=" +
        str(args.corpus_limit) + "）")
    base = baseline_corpus(stage0, bins, args.corpus_limit, jobs)
    for layer_key in LAYERS:
        for (mode, _prefix) in layer_modes(layer_key):
            c = base["layers"][layer_key][mode]
            say("  %-12s %-7s ref=%-4d ok=%-4d bad=%-4d run_err=%-3d" % (
                layer_key, mode, c["ref"], c["ok"], c["bad"], c["run_err"]))
    for f in base["fails"]:
        say("  FAIL " + f["file"] + " " + f["layer"] + ":" + f["mode"] +
            " rc=" + str(f["rc"]) + " " + f["error"])
    say("  baseline_ok = " + str(base["baseline_ok"]))
    say("")
    say("## 3b. L4 check 扩展语料差分（tests/run + tests/fail + tests/strict，check_diff 口径）")
    check_diff = dict(files=0, counts=collections.OrderedDict(), fails=dict(), dirs=[])
    if "L4_typecheck" in bins:
        check_diff = check_diff_extended(stage0, bins["L4_typecheck"]["exe"],
                                         args.corpus_limit, jobs, prefix=["check"])
        cd = check_diff["counts"]
        say("  checked=%-4d agree=%-4d (%5.1f%%) pos=%d/%d neg=%d/%d line=%d/%d fp=%d fn=%d" % (
            cd["checked"], cd["agree"], cd["rate"], cd["pos_ok"], cd["pos_tot"],
            cd["neg_ok"], cd["neg_tot"], cd["line_ok"], cd["line_tot"],
            cd["fp"], cd["fn"]))
        for k in ("fp", "fn"):
            for f in check_diff["fails"][k][:5]:
                say("  " + k.upper() + " " + f["file"] + " gold=" + f.get("gold", "") +
                    " ours=" + f.get("ours", ""))
    else:
        say("  （L4 基线未构建，跳过）")
    say("")
    say("## 4. pa_compiler canonical 分层尝试")
    say("")
    say("## 3c. L5 基线：整个编译器（前端+lower+asm+驱动）canonical 全链（IR+asm 逐字节）")
    l5 = dict(available=False)
    if args.no_l5:
        say("  --no-l5：跳过")
    elif "L5_full" in bins:
        l5 = l5_canonical_baseline(stage0, bins["L5_full"]["exe"], work,
                                   args.corpus_limit, jobs)
        l5["available"] = True
        lc = l5["counts"]
        say("  cases=%-3d ref_ok=%-3d accepted=%-3d ir=%-3d asm=%-3d rejected=%-2d" % (
            lc["files"], lc["ref_ok"], lc["accepted"], lc["ir_ok"], lc["asm_ok"],
            lc["rejected"]))
        for f in l5["fails"]:
            say("  FAIL " + f["file"] + " " + f.get("kind", "") +
                (" " + f["error"] if f.get("error") else ""))
        say("  L5 canonical baseline_ok = " + str(lc["baseline_ok"]))
        if args.l5_check_diff:
            l5cd = check_diff_extended(stage0, bins["L5_full"]["exe"],
                                       args.corpus_limit, jobs, prefix=["check_probe"])
            l5["check_diff"] = l5cd
            cd = l5cd["counts"]
            say("  check_diff checked=%-4d agree=%-4d (%5.1f%%) pos=%d/%d neg=%d/%d "
                "line=%d/%d fp=%d fn=%d" % (
                    cd["checked"], cd["agree"], cd["rate"], cd["pos_ok"],
                    cd["pos_tot"], cd["neg_ok"], cd["neg_tot"], cd["line_ok"],
                    cd["line_tot"], cd["fp"], cd["fn"]))
    else:
        say("  （L5 基线未构建，跳过）")
    if l5.get("available"):
        l5["acceptance"] = l5_acceptance_summary(base, l5)
        if args.l5_check_diff:
            say("")
            say("  ### L5 全口径验收（tokens/ast/check + canonical IR/asm + check_diff）")
            say_l5_acceptance(l5["acceptance"])
        else:
            say("  L5 全口径（tokens/ast/check + ir/asm；未跑 check_diff）all_ok = " +
                str(l5["acceptance"]["ok"]))
    say("")
    say("## 4. pa_compiler canonical 分层尝试")
    if args.pa_compiler:
        pc_info = dict(exe=os.path.abspath(args.pa_compiler), rc=0, ms=0,
                       lines=0, error="", src="")
    else:
        pc_info = build_pa_compiler(stage0, work)
        say("  build pa_compiler %d 行 rc=%d %d ms" % (pc_info["lines"], pc_info["rc"],
                                                       pc_info["ms"]))
    if pc_info["rc"] != 0:
        sys.stderr.write("splice: pa_compiler build failed: " + pc_info["error"][:400] + NL)
        return 2
    pc = pc_info["exe"]
    attempts = probe_layers_canonical(pc, manifest, work)
    accepted = [k for k in attempts if attempts[k]["accepted"]]
    say("  accepted = " + str(len(accepted)) + "/" + str(len(LAYERS)) + " " + repr(accepted))
    say("")
    say("## 5. stage1 验收钩子")
    hooks = collections.OrderedDict()
    for layer_key in accepted:
        say("  hook " + layer_key + "（pa_compiler canonical 产物）")
        hooks[layer_key] = hook_layer(layer_key, "pa_compiler", stage0, pc, manifest,
                                      work, base, args.corpus_limit, jobs)
        h = hooks[layer_key]
        say("    stage=" + h["stage"] + " ok=" + str(h["ok"]) +
            (" error=" + h.get("error", "") if h.get("error") else ""))
    if not accepted:
        say("  未触发（全部分层 canonical 均被拒绝；首错见上）")
    hook_self = collections.OrderedDict()
    if args.hook_self_check:
        say("")
        say("## 5b. 钩子自检（stage0 asm 代跑 pa_compiler 产物，验证判定逻辑）")
        for layer_key in LAYERS:
            say("  hook-self-check " + layer_key)
            hook_self[layer_key] = hook_layer(layer_key, "stage0_asm", stage0, pc, manifest,
                                              work, base, args.corpus_limit, jobs)
            h = hook_self[layer_key]
            say("    stage=" + h["stage"] + " ok=" + str(h["ok"]) +
                (" error=" + h.get("error", "") if h.get("error") else ""))
            if h["stage"] == "done":
                for mode, mm in h["milestones"].items():
                    say("    %-7s vs_baseline %d/%d vs_stage0 %d/%d milestone=%s" % (
                        mode, mm["vs_baseline"]["ok"], mm["vs_baseline"]["bad"],
                        mm["vs_stage0"]["ok"], mm["vs_stage0"]["bad"],
                        str(mm["milestone"])))
    target_layer = "L4_typecheck" if "L4_typecheck" in LAYERS else "L3_full"
    stage1_achieved = bool(hooks.get(target_layer, {}).get("ok", False))
    target_full = "L5_full" if "L5_full" in LAYERS else target_layer
    stage1_full_achieved = bool(hooks.get(target_full, {}).get("ok", False))
    say("")
    say("## 6. G 清单对接")
    probe = load_probe_module()
    g = dict(available=(probe is not None), features=collections.OrderedDict(),
             counts=collections.OrderedDict(), status=collections.OrderedDict(),
             cases=[], blockers=collections.OrderedDict())
    if probe is not None:
        for gid, feat in probe.FEATURES.items():
            g["features"][gid] = dict(title=feat["title"], counters=list(feat["counters"]))
        g["counts"] = g_census_counts(manifest, probe)
        g["blockers"] = layer_blockers(attempts, probe)
        if not args.no_g_cases:
            g["status"], g["cases"] = run_g_cases(probe, pc, work)
            n_ok = len([1 for st in g["status"].values() if st["status"] == "已支持"])
            say("  G 已支持 " + str(n_ok) + "/" + str(len(g["status"])) +
                "；层首错疑似缺口: " + repr({k: v["gids"] for k, v in g["blockers"].items()}))
    else:
        say("  tools/selfhost_stage1_probe.py 不可用，跳过 G 清单")
    say("")
    say("## 6b. L4 typecheck 层缺口清单")
    l4gaps = dict(available=False)
    gaps_mod = load_l4_gaps_module()
    if gaps_mod is not None:
        l4_first = attempts.get("L4_typecheck", {}).get("first_error", "")
        l4gaps = gaps_mod.analyze(stage0, pc, work, l4_first)
        gs = l4gaps["summary"]
        say("  case 总数 %d；canonical 接受 %d，缺口 %d 项" % (
            gs["cases"], gs["canon_ok"], gs["gap_count"]))
        say("  缺口: " + ", ".join(gs["gap_items"]))
        say("  L4 首错: " + (l4_first or "-"))
    else:
        say("  tools/selfhost_l4_gaps.py 不可用，跳过")
    summary = dict(
        schema="r39-splice-stage1/1",
        generated_at=iso_now(),
        argv=sys.argv,
        work=work,
        git=git_info(),
        stage0=dict(path=stage0, version=stage0_version(stage0)),
        mains=args.mains,
        corpus=dict(dir=CORPUS_DIR, limit=args.corpus_limit, jobs=jobs,
                    files=base["files"]),
        splice=dict(validations_ok=ok, l3_dup_tops=l3["dup_tops"],
                    renames=renames),
        layers=manifest["layers"],
        baseline=dict(builds=bins, files=base["files"], baseline_ok=base["baseline_ok"],
                      layers=base["layers"], fails=base["fails"]),
        pa_compiler=dict(path=pc, src=pc_info.get("src", ""),
                         build=dict(rc=pc_info["rc"], ms=pc_info["ms"],
                                    lines=pc_info["lines"], error=pc_info["error"]),
                         attempts=attempts, accepted=len(accepted)),
        check_diff=check_diff,
        l4_gaps=l4gaps,
        l5=l5,
        stage1=dict(achieved=stage1_achieved, hooks=hooks, hook_self_check=hook_self,
                    achieved_full=stage1_full_achieved,
                    tail=dict(accepted=accepted, target=target_layer, target_full=target_full)),
        g=g,
        timings=dict(total_ms=int((time.time() - t_start) * 1000)),
    )
    summary_path = os.path.join(work, "summary.json")
    write_text(summary_path, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    report_path = os.path.join(work, "report.md")
    write_text(report_path, build_markdown(summary))
    if args.json:
        write_text(args.json, json.dumps(summary, indent=1, ensure_ascii=False) + NL)
    say("")
    say("## 7. 结果")
    say("  stage0 基线: " + ("100% 通过" if base["baseline_ok"] else "有 diff（见上）"))
    say("  pa_compiler canonical 接受: " + str(len(accepted)) + "/" + str(len(LAYERS)))
    say("  stage1-frontend(" + target_layer + "): " +
        ("达成" if stage1_achieved else "未达成"))
    say("  stage1-full(" + target_full + ", 整个编译器): " +
        ("达成" if stage1_full_achieved else "未达成"))
    if l5.get("available"):
        lc5 = l5["counts"]
        say("  L5 canonical 基线: ref_ok=%d/%d accepted=%d ir=%d asm=%d" % (
            lc5["ref_ok"], lc5["files"], lc5["accepted"], lc5["ir_ok"], lc5["asm_ok"]))
        acc = l5.get("acceptance") or {}
        say("  L5 全口径: all_ok=" + str(acc.get("ok", False)) + "（check/ir/asm" +
            ("+check_diff" if l5.get("check_diff") else "") + "）")
    if l4gaps.get("available"):
        say("  L4 typecheck 缺口: " + str(l4gaps["summary"]["gap_count"]) + " 项 " +
            ", ".join(l4gaps["summary"]["gap_items"]))
    say("  报告: " + report_path)
    say("  总结: " + summary_path)
    say("  用时: %d ms" % summary["timings"]["total_ms"])
    if not base["baseline_ok"]:
        return 1
    if l5.get("available") and not l5["counts"]["baseline_ok"]:
        sys.stderr.write("splice: L5 canonical baseline not 100%" + NL)
        return 1
    if args.l5_check_diff and l5.get("available") and \
            not (l5.get("acceptance") or {}).get("ok", False):
        sys.stderr.write("splice: --l5-check-diff: L5 全口径（check/ir/asm）未达标" + NL)
        return 1
    if args.require_stage1 and not stage1_achieved:
        sys.stderr.write("splice: --require-stage1: stage1-frontend not achieved" + NL)
        return 1
    if args.require_stage1_full and not stage1_full_achieved:
        sys.stderr.write("splice: --require-stage1-full: stage1-full not achieved" + NL)
        return 1
    return 0


def main(argv):
    argv = list(argv)
    if not argv or argv[0] not in ("gen", "stage1", "l5base"):
        argv = ["gen"] + argv
    ap = argparse.ArgumentParser(
        description="selfhost frontend splice harness (R37): deterministic rename + layered stage1 acceptance")
    sub = ap.add_subparsers(dest="cmd")
    gen = sub.add_parser("gen", help="生成 L0..L5 单文件 + driver + 校验/去重清单")
    add_common_args(gen)
    gen.add_argument("--l5-only", action="store_true",
                     help="只规划/生成 L5（多代理开发加速；L5 全局校验照跑）")
    gen.add_argument("--parallel-layers", action="store_true",
                     help="validate smaller layers concurrently with L5 in gen mode")
    gen.add_argument("--no-cache", action="store_true",
                     help="禁用 " + TRAIN_CACHE_ENV + " 增量 rename 缓存（强制新鲜）")
    l5b = sub.add_parser("l5base", help="L5 基线回归（stage0 编 L5 -> tokens/ast/check 100%%）")
    add_common_args(l5b)
    l5b.add_argument("--stage0", default="", help="stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）")
    l5b.add_argument("--corpus-limit", type=int, default=0, help="0=全语料（默认）")
    l5b.add_argument("--jobs", type=int, default=8, help="语料对拍并发数（默认 8）")
    l5b.add_argument("--canonical", action="store_true",
                     help="加跑 canonical 全链（tests/compiler/asm_cases，IR/asm 逐字节）")
    l5b.add_argument("--check-diff", action="store_true",
                     help="加跑 check 扩展语料差分（tests/run+fail+strict）")
    st1 = sub.add_parser("stage1", help="分层 stage1 验收")
    add_common_args(st1)
    st1.add_argument("--stage0", default="", help="stage0 编译器（默认 PYADAMAS_STAGE0 / build/lead/pyadamas）")
    st1.add_argument("--pa-compiler", default="", help="复用已有 pa_compiler（默认现场构建）")
    st1.add_argument("--corpus-limit", type=int, default=0, help="0=全语料（默认）")
    st1.add_argument("--jobs", type=int, default=8, help="语料对拍并发数（默认 8）")
    st1.add_argument("--hook-self-check", action="store_true",
                     help="用 stage0 asm 代跑 stage1 钩子，验证判定逻辑")
    st1.add_argument("--require-stage1", action="store_true",
                     help="未达成 stage1 时返回 1（最终闸门用）")
    st1.add_argument("--require-stage1-full", action="store_true",
                     help="未达成 stage1-full（L5 整个编译器被接受）时返回 1")
    st1.add_argument("--no-l5", action="store_true",
                     help="跳过 L5（整个编译器）canonical 基线")
    st1.add_argument("--l5-check-diff", action="store_true",
                     help="L5 全口径验收钩子：check（tests/fail+strict 差分）+ ir/asm（canonical"
                          " 逐字节）+ tokens/ast/check；任一不达标返回 1")
    st1.add_argument("--no-g-cases", action="store_true", help="跳过 G 最小 repro case 实跑")
    args = ap.parse_args(argv)
    try:
        if args.cmd == "gen":
            # ASTs live until the end of this one-shot command. Do not repeatedly
            # rescan the whole growing graph in the cyclic collector.
            enabled = gc.isenabled()
            try:
                gc.disable()
                return cmd_gen(args)
            finally:
                if enabled:
                    gc.enable()
        if args.cmd == "l5base":
            return cmd_l5base(args)
        return cmd_stage1(args)
    except SpliceError as e:
        sys.stderr.write("splice: " + str(e) + NL)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
