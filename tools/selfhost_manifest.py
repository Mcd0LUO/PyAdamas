#!/usr/bin/env python3
"""tools/selfhost_manifest.py -- single source of truth for compiler shard concatenation order.

All harnesses and tools read shard order from this module (never glob/sort).
CLI usage:
  python3 tools/selfhost_manifest.py --group asm          # Print explicit relative shard paths
  python3 tools/selfhost_manifest.py --emit compiler      # Print concatenated compiler source
  python3 tools/selfhost_manifest.py --emit asm_ir        # Print concatenated IR assembler source
  python3 tools/selfhost_manifest.py --emit-modules DIR   # Emit assembled module files
  python3 tools/selfhost_manifest.py --list               # List all groups
"""
import argparse
import collections
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from compiler_layout import source_path
SELFHOST = os.path.join(ROOT, "src")
NL = chr(10)

# Explicit concatenation order (never rely on glob/sort).
GROUPS = collections.OrderedDict([
    ("shared", ["shared_compare.py"]),
    ("number", ["shared_number.py"]),
    ("facts", ["shared_type_rules.py", "shared_facts.py", "shared_operands.py",
               "shared_runtime_layout.py", "shared_runtime_abi.py"]),
    ("lexer", ["lexer.py"]),
    ("parser", ["parser.py", "parser_parse.py", "parser_atom.py", "parser_methods2.py", "parser_main.py"]),
    ("desugar", ["desugar.py", "desugar_class.py", "desugar_dataclass.py"]),
    ("typecheck", ["typecheck.py", "tc_helpers.py", "tc_decl.py", "tc_stmt.py", "tc_expr.py", "tc_methods.py", "tc_main.py"]),
    ("asm", ["asm_abi.py", "asm_parse_meta.py", "asm_machine_abi.py", "asm_machine_frame.py",
             "asm_machine.py", "asm_parse.py", "asm_sort.py", "asm_emit_fixed.py",
             "asm_machine_schedule.py", "asm_analysis.py",
            "asm_o2a.py", "asm_win64.py", "asm_o2.py",
             # asm_o2a adds in-process metadata handoff from the frame-record scan list /
             # temp-area scan bitmap (lower slot_unknown pool + vreg maybe-pointer pool; zero calls at -O0).
             # asm_nn.py adds the in-process vreg_nonneg handoff (lower NN pool + inline
             # INL_NN sparse table + -O2 div-const predicate consumer; zero calls at -O0).
             "asm_nn.py",
             # -O2 caller-saved variable pool (must-clean clobber analysis + %r11 allocation;
             # gated by PYADAMAS_RA_CALLER).
             "asm_o2_ra.py",
             # Production RA: named-slot linear scan (integer + float pools of assign_slot_regs_linear;
             # gated by PYADAMAS_NO_RA: unset = production default, =1 = old frequency path / contract env).
             "asm_o2_ra2.py",
             # -O2 guarded direct calls / leaf inlining (port of the reference vcall_inline).
             "asm_o2_devirt.py",
            # -O2 checked index get/set + str index inline fast path.
            "asm_o2_idx.py",
            "asm_o2_idx_tail.py",
            # Safe dual-lane packed ops for list[float] contiguous update windows (fp_try_window runtime call).
            "asm_o2_fpwin.py",
            # -O2 list.append inline fast path (ListAppend branch of gen_append_inline;
            # dispatched from gen_call_rt in asm_emit).
             "asm_o2_append.py",
             # Minimal vectorization subset: -O2 reduction loop template A (SSE2/AVX2/AVX-512
             # emission; dispatched at block head in asm_func.emit_block; zero calls at -O0).
             "asm_o2_vec.py",
             "asm_o2_vec2.py",
             "asm_o2_vec3.py",
             # Block emission order reordering (faithful port of the reference layout;
             # called at runtime from emit_func; depends on ASM_OPT2 in asm_o2 and block_terminated in asm_emit).
            "asm_o2_layout.py",
            # Offline PGO profiles / training probes / layout branch probabilities (explicit PYADAMAS_PGO_* only).
            "asm_pgo.py",
            # Parameter entry ABI register pinning (port of the reference param_pin;
            # called by analyze_func before named-slot promotion).
             "asm_o2_pin.py",
             # -O2 float named-slot promotion to xmm8-15 + call-site spill/reload
             # (port of hot_fp / fp mask from the reference regalloc_scan/regalloc).
             "asm_o2_fpslot.py",
             # Fixed-width integer (i8..u64) asm emission (port of int_fixed; called by asm_emit_alu).
             "asm_emit_alu.py", "asm_emit.py", "asm_func.py", "asm_function_body.py", "asm_data.py", "asm.py",
             # Module compile chain: module .s emission (__pa_init/ready/roots/class exports;
             # entry main wrapper moved in as-is) and module-mode state (MOD_*).
             # After asm.py (functions resolved at runtime).
             "asm_mod.py",
             # asm group entry main (sys.exit(main())) tail split out to keep each shard <=1200 lines.
             "asm_main.py"]),
    ("lower", ["lower_base.py", "lower_syntax.py", "lower_conversion.py", "lower_base_a.py",
              "lower_builder.py", "lower_ownership.py", "lower_ir.py",
              # Module chain: annotation decode table / ann_* helpers / sup_ty type surface
              # split from the lower_ir tail (line limit hit after extending module source annotations to file etc.).
              "lower_ir_a.py", "lower_decl.py",
              # lower_decl tail (class attribute load/store lowering) split out to keep <=1200 lines.
              "lower_decl_a.py",
              "lower_import.py", "lower_native.py",
              # Module chain: deque/range length and rng-first-arg member remainder split from
              # the lower_native tail (line limit hit after module source integration).
              "lower_native_a.py",
              # Native member remainder paths (operator.index/length_hint, os.makedirs, unified
              # native-table argument binding); depends on mod_* tables in lower_native and lower_ir emission primitives.
              "lower_native2.py",
              "lower_json.py",
              "lower_vthread.py",
              "lower_match.py",
              # Pure Python module from-import tail (in-function local slot binding + *args
              # variadic module function interface/call-site packing; split from lower_pymod tail to keep <=1200 lines).
              "lower_pymod.py", "lower_pymod_dispatch.py", "lower_pymod_a.py",
              "lower_pymodimp.py", "lower_pymodcls.py", "lower_pymod_methods.py", "lower_cabi_types.py",
              "lower_cimport.py",
              # Native module classes (datetime/pathlib/re/collections.deque): rt direct-call table
              # for constructors/methods/attributes/module functions (matching reference lower/module + lower/method semantics);
              # depends on lower_native (mod_* tables) and lower_ir/lower_base emission primitives, called by
              # lower_expr/lower_call/lower_op -- placed after the module-class layer and before lower_expr.
              "lower_natcls.py", "lower_pathtext.py", "lower_itertools.py",
              # Class method/constructor ABI argument binding (defaults/keyword-only/*args/**kwargs;
              # matching reference bind_args), called by the lower_expr class prescan and lower_call
              # constructor/method call sites -- placed before lower_expr.
              "lower_methodargs.py",
              # Multiple-inheritance base resolution / MRO / layout bases / field prefixes / vtable
              # merge (dataclass expansion split from lower_expr to keep the line limit; placed before lower_expr).
              "lower_inherit.py",
              "lower_enum.py",
              "lower_expr.py", "lower_expr_type.py", "lower_expr_a.py", "lower_expr_gen.py", "lower_expr2.py", "lower_sequence_ops.py", "lower_op.py",
              # Module chain: big/generic compare/contains/truth/boolop/ifexp split from the
              # lower_op tail (line limit hit after tuple in / isinstance set).
              "lower_op_a.py", "lower_op_eq.py", "lower_print.py",
              "lower_op_method.py",
              "lower_op_method_a.py",
              # lower_call head (repr(tuple)/str(tuple) helpers + constructor lowering) split out to keep <=1200 lines.
              "lower_arg_plan.py", "lower_call_b.py", "lower_call.py", "lower_call_c.py", "lower_call_gen.py", "lower_call_a.py",
              "lower_call2.py", "lower_indirect.py", "lower_fill.py",
              "lower_stmt.py", "lower_augassign.py", "lower_stmt_a.py", "lower_stmt_z.py", "lower_raise.py",
              # assert statement lowering (port of lower_assert from the reference exc).
              "lower_assert.py",
              "lower_stmt2.py",
              # Narrow inference for unannotated params/returns (call-site evidence + return
              # expressions, fail-closed; called by lower_module_ir after precompute).
              "lower_infer.py",
              "lower_infer2.py",
              # for-iteration continuation surface (class __iter__ returning generator/list/unknown),
              # unknown iterable AnyIterList, list(class generator) materialization, class __getitem__ indexing,
              # forward-reference string annotations on module interfaces. Purely additive, no ordering dependency.
              "lower_for_cls.py",
              "lower_body_analysis.py",
              # Coroutine return types, async generator elements and runtime representation.
              "lower_coro.py",
              # Context managers (sync/async), async iteration, exception and early-exit cleanup.
              "lower_with.py",
              # Exception expansion rewrite ported from the reference exc (try/except/finally
              # lowering + collect_zero_cost_tries shape detection; registered in selfhost_split_check).
              "lower_exc.py",
              "lower_mod.py", "lower_transport.py", "lower_mod_a.py", "lower_mod2.py",
              # Minimal async/await coroutine subset (additive: gen.* state machine / asyncio
              # run+sleep / gen metadata side channel; ordering contract in the file header).
              "lower_async.py",
              # asyncio primitive instance method table (annotation/type/rt direct-call lowering for
              # Event/Lock/Queue/Semaphore; split from the lower_async tail to keep the line limit).
              "lower_async2.py",
              # Minimal generator subset (yield state machine / generator heap frame / for-gen
              # iteration branch; ordering contract in the file header; depends on the gen state machine
              # skeleton and gen metadata side channel in lower_async).
              "lower_gen.py",
              # Generator extensions (two-phase element types / suspend primitives / yield from sequence /
              # list(gen)/next(gen)/send/generator method compile pairs; split again due to lower_gen line limit).
              "lower_gen2.py",
              # Nested function/closure subset (additive; ordering contract in the file header).
              "lower_closure.py",
              # isinstance/type/zip/min/max/divmod + type-name methods.
              "lower_intbytes.py", "lower_builtin2.py", "lower_builtin2_a.py", "lower_builtin3.py",
              # set/frozenset container surface + dict method remainder (additive tail; called by
              # lower_expr/lower_op/lower_builtin2/lower_op_method/lower_print/lower_stmt, must come after them).
              "lower_set.py",
              # Read-only borrow slot refinement ported from the reference borrow (-O2 post-lowering
              # refinement; called by the lower_mod2 finalize section; ordering contract in the file header).
              "lower_borrow.py",
              # Single owner of in-place list suffix shrinking (port of the reference list_suffix;
              # -O2 post-lowering refinement; after lower_borrow and before lower_io; called by the
              # lower_mod2 finalize section, ordering contract in the file header).
              "lower_listsuffix.py",
              # lower_base_a adds lower_meta_pools_fill (per-function slot_unknown history bits + base
              # vreg maybe-pointer bit pool; IR text unchanged, -O0 output unchanged), called at the end of
              # lower_mod2; lower_stmt store_slot sets slot_unknown like the reference.
              # bytes literal non-ASCII raw bytes (IR pool pub/quote semantics), for file-object iteration,
              # pathlib element iteration/variadic tuple, f-string Path/container format conversion.
              # Depends on primitives in lower_for_cls/lower_stmt/lower_mod2/lower_async2 (functions
              # resolved after module load), placed at the end of the lower group.
              "lower_io.py", "lower_fixed.py",
              # subprocess module lowering table/manual argument assembly (common run keywords +
              # CompletedProcess attribute surface); at the end of the lower group (table objects already defined).
              "lower_subprocess.py",
              # Comprehension (LC/SetComp/DictComp) expression-level lowering (minimal branch ported
              # from the reference comp); at the end of the lower group (depends on expr_type/gen_expr/
              # container/RC helpers from earlier shards, functions resolved after module load).
              "lower_comp.py",
              # Module compile chain: lower branch for imported modules (__pa_init/None/module name/
              # exit cleanup dispatch/top-level detection; at the end of the lower group, functions resolved at runtime).
              "lower_modmode.py",
              # Module chain: container element domain conversion (bad_elem/promote_container) and
              # unified argument binding entry (bind_args two-pass order) -- at the end of the lower group (purely additive).
              "lower_promote.py"]),
    # irframe: structured IR framework (IR text <-> Module/Func/Block/Inst object model +
    # CFG/use-def/string pool). ir_optmeta only attaches register, closure and string metadata
    # to the IR built in this compilation. Optimizer pass entry belongs to opt_registry;
    # order is lower -> ir -> opt -> pc.
    ("ir", ["ir_model.py", "ir_optmeta.py", "ir_flow.py", "ir_calls.py", "ir_ownership.py", "ir_analysis.py", "ir_memoryssa.py", "ir_verify.py",
            "ir_rc_verify.py",
            "ir_frontier.py", "ir_copies.py", "ir_scalar.py", "ir_phi_simplify.py", "ir_replace.py"]),
    # IR text -> IR text optimization passes (opt-in, off by default; opt_fold.py is the gated
    # entry, opt_licm.py is LICM, opt_bce.py is while-BCE, opt_ilv.py is affine IV versioning,
    # opt_inline.py is static small-function inlining; all only called by pa_compiler.py --opt=;
    # placed before the pc group = concat order lower -> ir -> opt -> pc).
    # Order within opt matches the reference pass order: fold -> inline -> licm -> ifconv -> ilv -> bce;
    # opt_inline.py depends on text analyses in opt_bce.py such as bce_ty_heap/bce_rt_name (functions
    # resolved after module load). opt_ifconv.py (port of if_convert_accumulators) and
    # opt_pipe.py (-O2 pipeline framework: PIPE order table + driver + report; placed last, depends only on the registry) were added.
    # opt_rc.py was added (rc_redundant_pairs/rc_immortal_elide from the reference rc; reuses the text
    # analysis helpers in opt_bce.py, placed before opt_pipe.py).
    ("opt", ["opt_registry.py", "opt_fold.py", "opt_sccp.py", "opt_gvn.py", "opt_dse.py", "opt_escape.py", "opt_escape_local.py", "opt_licm.py", "opt_bce.py", "opt_ilv.py",
             "opt_inline.py", "opt_selfun.py", "opt_ifconv.py", "opt_fwd.py", "opt_unroll.py",
             "opt_dict.py", "opt_rotate.py", "opt_rc.py", "opt_parity.py", "opt_exc.py",
             "opt_gpromote.py", "opt_vbounds.py", "opt_cse.py", "opt_lptr.py", "opt_and.py",
             "opt_arg.py", "opt_jump.py", "opt_pipe.py"]),
    ("arm", ["asm_aarch64.py"]),
    # pc_irfast.py = fast IR text loading + fast source text scan for the canonical path
    # (additive; must come before pa_compiler, called by compile_canonical).
    # pc_irfast.py hot-path micro-optimizations (first-char/char predicates instead of per-line slicing,
    # note and call-arg fast paths, block insts cache) -- implementation only, no shards added/removed
    # or reordered; output byte-identical.
    # CLI: pc_cli.py = user CLI of the self-hosted compiler (build/run/asm/check/deps/--help).
    # Native classes are fully defined in pc_native; later helpers take the instance explicitly.
    # Module compile chain: pc_mod.py = compile driver for pure Python stdlib/user modules (entry .s scans
    # module symbols -> recursive module-mode emit/assemble/cache -> link list).
    ("pc", ["pc_base.py", "pc_diagnostics.py", "pc_irfast.py", "pc_cli.py", "pc_cli_link.py", "pc_mod.py", "pc_pkg.py", "pc_pkg_io.py", "pc_pkg_store.py", "pc_lto.py", "pc_win.py", "pc_native.py", "pa_compiler.py", "pc_tail.py"]),
])

# Canonical compiler concatenation = parser (tail main cut) + desugar + asm (tail main cut) + lower + ir + opt + pc (including main).
# Front-end desugar (AST -> AST: lambda/genexp/comprehensions/decorators/map-filter/slice/big folding)
# sits after parser and before lower, matching the reference order "desugar before typecheck/lower".
COMPILER_GROUPS = ("parser", "desugar", "facts", "asm", "lower", "ir", "opt", "arm", "pc")
# After concatenating into a single file, module-level imports of shards split from a group cannot remain
# (parser already defines the same symbols above); maps group name -> line prefixes to strip.
# stdlib imports (sys/dataclasses/os.path) are kept.
COMPILER_STRIP_IMPORTS = {"desugar": ("from parser import",)}
MAIN_MARK = 'def main() -> int:'


# A native-only declaration is kept as a comment through CPython AST
# validation. Expand exactly one complete line, without changing line numbers.
JOBS_ABI = os.path.join(ROOT, "bootstrap", "_pa_jobs.cpya")
JOBS_IMPORT = "cimport _pa_jobs as pa_jobs"


def native_source(text):
    marker = NL + "#" + JOBS_IMPORT + NL
    if text.count(marker) > 1:
        raise ValueError("duplicate process binding")
    return text.replace(marker, NL + JOBS_IMPORT + NL)


def group_files(name):
    if name not in GROUPS:
        raise KeyError("unknown selfhost group: " + name)
    return list(GROUPS[name])


def group_paths(name, selfhost=SELFHOST):
    return [source_path(f, selfhost) for f in group_files(name)]


def shard_digest():
    """SHA-256 over manifest-ordered (repo-relative path, content) shard pairs.

    Freshness token for build/gate reports. Reads each shard once (~0.2 s for
    the whole tree) instead of re-emitting or parsing concatenated sources.
    """
    digest = hashlib.sha256()
    seen = set()
    for group in GROUPS:
        for path in group_paths(group):
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            rel = os.path.relpath(real, ROOT).replace(os.sep, "/")
            with open(real, "rb") as stream:
                data = stream.read()
            digest.update(rel.encode("utf-8") + b"\0")
            digest.update(hashlib.sha256(data).digest())
    return digest.hexdigest()


_READ_CACHE: dict[str, tuple[int, int, str]] = {}


def read_text(path):
    # Shard text is re-read by every group/pipeline entry; cache by stat so a
    # rewritten file is still observed while repeated builds stop re-reading.
    st = os.stat(path)
    hit = _READ_CACHE.get(path)
    if hit is not None and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    with open(path, "r", encoding="utf-8", errors="surrogateescape") as f:
        text = f.read()
    _READ_CACHE[path] = (st.st_mtime_ns, st.st_size, text)
    return text


def write_text(path, text):
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    with open(path, "w", encoding="utf-8", errors="surrogateescape") as f:
        f.write(text)


def ensure_nl(text):
    if text and not text.endswith(NL):
        return text + NL
    return text


def cut_tail_main(text):
    """Cut from the last `def main() -> int:` (including the entry call after it) to end of file."""
    lines = text.split(NL)
    if lines and lines[-1] == "":
        lines = lines[:-1]
    for i, ln in enumerate(lines):
        if ln == MAIN_MARK:
            return NL.join(lines[:i]) + NL
    return text

def load_ir_reference(parts=()):
    """One fresh Python oracle per call. Keep pass prerequisites explicit."""
    namespace = {}
    for logical in (*group_files("shared"), *group_files("facts"), "ir_model.py",
                    "ir_flow.py", "ir_calls.py", "ir_ownership.py", "ir_analysis.py", "ir_memoryssa.py", "ir_verify.py",
                    "ir_rc_verify.py",
                    "ir_frontier.py", "ir_copies.py", "ir_scalar.py", "ir_phi_simplify.py", "ir_replace.py", *parts):
        exec(compile(read_text(source_path(logical)), logical, "exec"), namespace)
    return namespace



def group_text(name, cut_main=False, *, standalone=True):
    # A standalone parser, IR harness or assembler needs its vocabulary.
    # A complete compiler links it just once, before its first consumer.
    parts = []
    if name in ("lexer", "parser"):
        parts.append(group_text("number"))
    if standalone and name in ("parser", "asm", "ir"):
        parts.append(group_text("shared"))
    if standalone and name in ("asm", "ir", "lower"):
        parts.append(group_text("facts"))
    for f in group_files(name):
        text = read_text(source_path(f))
        if cut_main:
            text = cut_tail_main(text)
        parts.append(ensure_nl(text))
    return "".join(parts)

def strip_import_lines(text, prefixes):
    """Delete whole lines whose stripped start matches any prefix; used for single-file compiler concatenation."""
    if not prefixes:
        return text
    out = []
    for ln in text.split(NL):
        s = ln.lstrip()
        hit = False
        for p in prefixes:
            if s.startswith(p):
                hit = True
                break
        if not hit:
            out.append(ln)
    return NL.join(out)


def stage_jobs_abi(directory):
    import shutil
    shutil.copyfile(JOBS_ABI, os.path.join(directory, "_pa_jobs.cpya"))


def compiler_text(extra_srcs=None, *, native=True):
    parts = [group_text("shared")]
    for name in COMPILER_GROUPS:
        if name == "pc" and extra_srcs:
            # --extra-src contract (bootstrap_fixedpoint2): inserted between lower and pc, tail main cut.
            for p in extra_srcs:
                parts.append(ensure_nl(cut_tail_main(read_text(p))))
        text = group_text(name, cut_main=(name in ("parser", "asm")), standalone=False)
        parts.append(ensure_nl(strip_import_lines(text, COMPILER_STRIP_IMPORTS.get(name, ()))))
    return native_source("".join(parts)) if native else "".join(parts)


def asm_ir_text():
    return group_text("asm")


def frontend_text():
    return read_text(source_path("frontend.py"))


def strip_split_headers(text):
    """Kept for caller compatibility; shards now use ordinary file-header comments."""
    return text


def group_plain_text(name):
    """Return concatenated shard text for a logical group."""
    return "".join(read_text(source_path(f)) for f in group_files(name))


def plain_file_names():
    """Logical file names for concatenated analysis tools."""
    return collections.OrderedDict([
        ("lexer", "lexer.py"),
        ("parser", "parser.py"),
        ("desugar", "desugar.py"),
        ("typecheck", "typecheck.py"),
        ("asm", "asm.py"),
        ("lower", "lower.py"),
        ("pc", "pa_compiler.py"),
    ])


def emit_plain_modules(outdir):
    """Write concatenated group sources to outdir for whole-file analysis tools."""
    paths = []
    for group, name in plain_file_names().items():
        p = os.path.join(outdir, name)
        write_text(p, group_plain_text(group))
        paths.append(p)
    return paths


def module_texts():
    """Assembled module texts for module builds."""
    return collections.OrderedDict([
        ("lexer", group_text("lexer")),
        ("parser", group_text("parser")),
        ("desugar", group_text("desugar")),
        ("typecheck", group_text("typecheck")),
        ("frontend", frontend_text()),
    ])


def emit_modules(outdir):
    paths = []
    for name, text in module_texts().items():
        p = os.path.join(outdir, name + ".py")
        write_text(p, text)
        paths.append(p)
    return paths


def main(argv=None):
    ap = argparse.ArgumentParser(description="selfhost 拼接顺序单一事实来源（R43）")
    ap.add_argument("--group", help="打印组内显式文件列表（相对仓库根，一行一个）")
    ap.add_argument("--emit", choices=["compiler", "asm_ir"], help="打印拼接源码到 stdout")
    ap.add_argument("--emit-modules", metavar="DIR", help="生成 module-build 用的整模块文件")
    ap.add_argument("--extra-src", action="append", default=[], metavar="PATH",
                    help="--emit compiler 时在 lower 与 pc 之间插入的额外源码（裁尾 main）")
    ap.add_argument("--abi-dir", help="在编译器源码同目录写入 Linux 进程声明")
    ap.add_argument("--list", action="store_true", help="列出所有组及文件")
    ap.add_argument("--shards-sha256", action="store_true", help="打印分片集合摘要（manifest 顺序）")
    args = ap.parse_args(argv)
    if args.shards_sha256:
        print(shard_digest())
        return 0
    if args.group:
        for f in group_files(args.group):
            print(os.path.relpath(source_path(f), ROOT))
        return 0
    if args.emit:
        text = (compiler_text(args.extra_src) if args.emit == "compiler"
                else asm_ir_text())
        if args.emit == "compiler" and args.abi_dir:
            stage_jobs_abi(args.abi_dir)
        sys.stdout.write(text)
        return 0
    if args.emit_modules:
        emit_modules(args.emit_modules)
        return 0
    if args.list:
        for name, files in GROUPS.items():
            print("%-10s %s" % (name, " ".join(files)))
        return 0
    ap.print_help()
    return 2


if __name__ == '__main__':
    sys.exit(main())
