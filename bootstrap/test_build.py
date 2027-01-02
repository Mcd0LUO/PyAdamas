"""The seed is checked before execution; a raw offline copy follows the same rule."""
from pathlib import Path
import tempfile
import unittest

import build


class SeedTests(unittest.TestCase):
    def test_win64_runtime_abi(self):
        import parallel
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for digest in parallel.PRE_TLS_SEEDS:
                with self.assertRaisesRegex(ValueError, "pre-TLS"):
                    parallel.win64_runtime(root, digest)
            seed = root / "rt_win64_seed.a"
            seed.touch()
            for digest in parallel.PRE_TLS_SEEDS:
                self.assertEqual(parallel.win64_runtime(root, digest), seed)
            self.assertEqual(parallel.win64_runtime(root, "new"), root / "rt_win64_full.a")

    def test_reject_wrong_binary(self):
        with tempfile.TemporaryDirectory() as work:
            source = Path(work) / "wrong"
            source.write_bytes(b"not a verified compiler")
            target = Path(work) / "seed"
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                build.unpack(source, target)
            self.assertFalse(target.stat().st_mode & 0o111)

    def test_current_seed_lock_and_digest(self):
        import hashlib
        import lzma
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp, patch.object(build, "BOOT", Path(tmp)):
            root = Path(tmp)
            data = build.CURRENT.encode()
            digest = hashlib.sha256(data).hexdigest()
            (root / build.SEED_LOCKS[build.CURRENT]).write_text(
                f"seed_file={build.CURRENT}.xz\nseed_sha256={digest}\n")
            (root / f"{build.CURRENT}.xz").write_bytes(lzma.compress(data))
            build.unpack_current(root / "reference")
            self.assertEqual((root / "reference").read_bytes(), data)
            build.unpack(root / f"{build.CURRENT}.xz", root / "candidate")
            self.assertEqual((root / "candidate").read_bytes(), data)
            (root / "bad.xz").write_bytes(lzma.compress(b"bad"))
            with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                build.unpack(root / "bad.xz", root / "wrong")
            self.assertFalse((root / "wrong").stat().st_mode & 0o111)

    def test_seed_cache_hit_and_tamper_recovery(self):
        import hashlib
        import lzma
        from unittest.mock import patch
        payload = b"verified-seed-binary"
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "seed.xz"
            src.write_bytes(lzma.compress(payload))
            cache = root / "seed-cache"
            calls = []
            orig_unpack = build.unpack
            def tracked(s, t, e=None):
                calls.append(t)
                return orig_unpack(s, t, e)
            with patch.object(build, "unpack", tracked):
                p1, got1, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual(got1, digest)
                self.assertEqual(len(calls), 1)
                p2, got2, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual((p1, got2), (p2, digest))
                self.assertEqual(len(calls), 1)
                # Tampering with cached executable must re-verify/re-unpack, never trust stale bytes.
                p2.write_bytes(b"tampered")
                p3, got3, _ = build.ensure_seed(src, cache, digest, "seed.exe")
                self.assertEqual(got3, digest)
                self.assertEqual(p3.read_bytes(), payload)
                self.assertEqual(len(calls), 2)


    def test_seed_download_cache_offline_and_tamper(self):
        import hashlib
        import io
        import lzma
        from unittest.mock import patch
        payload = b"downloaded-seed"
        archive = lzma.compress(payload)
        digest = hashlib.sha256(payload).hexdigest()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            lock = root / "seed.lock"
            lock.write_text(
                f"seed_file=seeds/linux.xz\nseed_sha256={digest}\n"
                "seed_url=https://example.invalid/linux.xz\n"
            )
            cache = root / "cache"
            calls = []
            def fake_urlopen(url, timeout=0):
                calls.append(url)
                return io.BytesIO(archive)
            env = {
                "PYADAMAS_SEED_CACHE": str(cache),
                "PYADAMAS_OFFLINE": "0",
                "PYADAMAS_SEED_MIRROR": "https://mirror.test/seeds",
            }
            with patch.object(build, "BOOT", root), patch.dict("os.environ", env, clear=False), \
                    patch.object(build.urllib.request, "urlopen", fake_urlopen):
                p1 = build.ensure_source_seed(build.CURRENT)
                self.assertEqual(p1.read_bytes(), archive)
                self.assertEqual(calls, ["https://mirror.test/seeds/linux.xz"])
                p2 = build.ensure_source_seed(build.CURRENT)
                self.assertEqual(p1, p2)
                self.assertEqual(len(calls), 1)
                p1.write_bytes(b"tampered")
                p3 = build.ensure_source_seed(build.CURRENT)
                self.assertEqual(p3.read_bytes(), archive)
                self.assertEqual(len(calls), 2)
                p3.unlink()
                with patch.dict("os.environ", {"PYADAMAS_OFFLINE": "1"}):
                    with self.assertRaisesRegex(SystemExit, "missing offline"):
                        build.ensure_source_seed(build.CURRENT)
            lock.write_text(
                f"seed_file=seeds/linux.xz\nseed_sha256={'0' * 64}\n"
                "seed_url=https://example.invalid/linux.xz\n"
            )
            with patch.object(build, "BOOT", root), patch.dict("os.environ", env, clear=False), \
                    patch.object(build.urllib.request, "urlopen", fake_urlopen):
                with self.assertRaisesRegex(SystemExit, "digest mismatch"):
                    build.ensure_source_seed(build.CURRENT)


    def test_environment_isolation(self):
        from unittest.mock import patch
        with patch.dict("os.environ", PYADAMAS_FORCE_STAGE0="1", PYADAMAS_RT_O="wrong", CANON_IR_TEXT="1"):
            env = build.environment(Path("out"))
        self.assertNotIn("PYADAMAS_FORCE_STAGE0", env)
        self.assertNotIn("CANON_IR_TEXT", env)
        self.assertEqual(env["PYADAMAS_RT_O"], str(Path("out") / "rt.o"))
        self.assertEqual(env["PYADAMAS_NO_FALLBACK"], "1")


class ModuleGraphTests(unittest.TestCase):
    def bind(self, texts, contracts):
        import ast
        import units
        graph = units.module_graph
        modules = [graph.parse(name, source, ast.parse(source)) for name, source in texts.items()]
        return [m.name for m in graph.resolve(modules, contracts, {})]

    def test_order_and_recursive_calls(self):
        source = {"use": "B: int = A + 1\ndef f() -> int:\n    return g()\n",
                  "api": "A: int = 1\ndef g() -> int:\n    return f()\n"}
        imports = {"use": {"api": "A g"}, "api": {"use": "f"}}
        self.assertEqual(self.bind(source, imports), ["api", "use"])
        self.assertEqual(self.bind(dict(reversed(source.items())), imports), ["api", "use"])

    def test_bad_imports_and_cycles(self):
        source = {"a": "A: int = B\n", "b": "B: int = A\n"}
        with self.assertRaisesRegex(ValueError, "initializer cycle"):
            self.bind(source, {"a": {"b": "B"}, "b": {"a": "A"}})
        with self.assertRaisesRegex(ValueError, "undeclared import"):
            self.bind(source, {"a": {}, "b": {}})
        with self.assertRaisesRegex(ValueError, "missing export"):
            self.bind(source, {"a": {"b": "typo"}, "b": {}})
        with self.assertRaisesRegex(ValueError, "ambiguous export"):
            self.bind({"a": "A = 1", "b": "A = 2"}, {"a": {}, "b": {}})

    def test_production_plan_independent_of_module_discovery(self):
        import units
        from unittest.mock import patch
        layer = units.splice.LAYERS["L5_full"]
        groups = units.manifest.COMPILER_GROUPS
        with tempfile.TemporaryDirectory() as tmp:
            normal = units.plan(18, 1, Path(tmp))
            with patch.dict(layer, modules=list(reversed(layer["modules"]))), \
                 patch.object(units.manifest, "COMPILER_GROUPS", tuple(reversed(groups))):
                other = units.plan(18, 1, Path(tmp))
        self.assertEqual(normal[1], other[1])
        # Check probe anchors against real units rather than a synthetic trace.
        import profile_short
        self.assertEqual(len(profile_short.instrument(normal[0])), len(normal[0]))
        for a, b in zip(normal[0], other[0], strict=True):
            self.assertTrue(a == b, f"reordering changed {a.module} unit {a.index}")


    def test_shards_are_disjoint(self):
        import units
        names = {"lexer", "parser", "typecheck", "desugar", *units.interfaces.IMPORTS}
        shards = units.module_shards(names, 18)
        self.assertEqual(sorted(i for group in shards.values() for i in group), list(range(1, 19)))
        self.assertGreater(len(shards["lower"]), 1)


class IrContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import units
        cls.ir = units.manifest.load_ir_reference()

    def module(self, *blocks):
        ir = self.ir
        module = ir["IRModule"]()
        body = [ir["IRBlock"](i, "test", [ir["ir_parse_inst"](line) for line in block])
                for i, block in enumerate(blocks)]
        module.funcs.append(ir["IRFunc"](0, "probe", "int", [], ["int"], body))
        return module

    def check(self, module):
        self.ir["verify_pass_ir"](module, "test")

    def test_verified_fresh_reference_transfers(self):
        ns = self.ir
        new = "%0 = list.new{}  ; list[int]"
        push = "_ = call.rt pa_rc_temp(%0)"
        take = "_ = call.rt pa_rc_temp_take(%0)"
        dec = "_ = call.rt pa_rc_dec(%0)"
        inc = "_ = call.rt pa_rc_inc(%0)"
        for rows in ([new, push, take, take], [new, dec, dec]):
            with self.assertRaises(ValueError):
                self.check(self.module(rows + ["return none"]))
        for rows in ([new, inc, dec, dec], [new, push, take, push, take],
                     [new, inc, push, push, take, take],
                     [new, dec, "%0 = list.new{}  ; list[int]", dec]):
            self.check(self.module(rows + ["return none"]))
        with self.assertRaises(ValueError):
            self.check(self.module([new, "%1 = mov %0  ; list[int]", dec, "jump bb1"],
                                   ["_ = call.rt pa_rc_dec(%1)", "return none"]))
        for both in (False, True):
            m = self.module([new, "branch %0, bb1, bb2"], [dec, "jump bb3"],
                            ([dec] if both else []) + ["jump bb3"], [dec, "return none"])
            if both:
                with self.assertRaisesRegex(ValueError, "double pa_rc_dec"):
                    self.check(m)
            else:
                self.check(m)

    def test_resource_release_through_wrappers(self):
        ns = self.ir
        m = self.module(["%0 = call.rt pa_handler_push()", "%1 = mov %0",
                         "_ = call.direct f1(%1)", "_ = call.rt pa_handler_leave(%0)", "return none"])
        for i, call in enumerate(("call.direct f2(%1)", "call.rt pa_handler_discard(%1)"), 1):
            f = self.module(["%0 = load.slot s0", "%1 = mov %0", "_ = " + call, "return none"]).funcs[0]
            f.index = i
            f.params = [ns["IRParam"](0, "int")]
            m.funcs.append(f)
        with self.assertRaisesRegex(ValueError, "released twice"):
            self.check(m)
        before = m.funcs[2].blocks[0].insts
        before.insert(2, ns["ir_parse_inst"]("_ = call.rt unknown()"))
        self.assertNotIn("effect:f1:0", ns["resource_summaries"](m))
        before[2] = ns["ir_parse_inst"]("%1 = const.int 0")
        self.assertNotIn("effect:f1:0", ns["resource_summaries"](m))

    def test_resource_exception_edge_uses_protected_entry(self):
        ns = self.ir
        m = self.module(["%0 = call.rt pa_handler_push()", "%1 = mov %0", "eh.begin",
                         "_ = call.rt pa_handler_leave(%1)", "return none"],
                        ["eh.landing.pad", "_ = call.rt pa_handler_discard(%0)", "return none"])
        self.check(m)  # normal and exceptional releases are mutually exclusive
        rows = m.funcs[0].blocks[1].insts
        rows.insert(2, ns["ir_parse_inst"]("_ = call.rt pa_handler_free(%1)"))
        with self.assertRaisesRegex(ValueError, "released twice"):
            self.check(m)
        marks = self.module(["%0 = call.rt pa_rc_mark()", "%1 = mov %0",
                             "_ = call.rt pa_rc_cleanup(%1)", "_ = call.rt pa_rc_cleanup(%0)"])
        self.check(marks)

    def test_direct_tuple_projector_requires_body_and_effect_proof(self):
        ns = self.ir
        for case in ("read", "capture", "observable", "extra", "out_of_range"):
            with self.subTest(case=case):
                m = self.module(["%0 = const.int 8  ; int", "%1 = const.int 9  ; int",
                                 "%2 = tuple.new{%0, %1}  ; tuple[int, int]",
                                 "%3 = call.direct f1(%2)  ; int", "return %3"])
                k = 3 if case == "out_of_range" else 1
                rows = ["%0 = load.slot s0  ; tuple[int, int]", f"%1 = const.int {k}  ; int",
                        "%2 = index.get %0[%1]  ; int", "return %2"]
                if case == "capture": rows.insert(1, "store.global g0, %0")
                if case == "extra": rows.insert(1, "_ = call.rt other()")
                if case == "observable": m.observable_frames = 1
                f = self.module(rows).funcs[0]
                f.index = 1
                f.slot_tys = ["tuple[int, int]"]
                f.params = [ns["IRParam"](0, f.slot_tys[0])]
                m.funcs.append(f)
                self.assertEqual(ns["ir_replace_local_tuples"](m)[0], int(case == "read"))
                if case == "read":
                    self.check(m)
                    move = m.funcs[0].blocks[0].insts[-2]
                    self.assertEqual((move.op, move.uses), ("mov", [1]))

    def test_reference_flow_across_recursive_calls_and_reload(self):
        ns = self.ir
        m = self.module(["%0 = list.new{}  ; list[int]", "%1 = mov %0  ; list[int]",
                         "%2 = list.new{}  ; list[int]", "_ = call.direct f1(%1)", "return none"])
        for i in (1, 2):
            body = ["%0 = load.slot s0  ; list[int]", "store.slot s1, %0", "jump bb1"]
            tail = ["%1 = load.slot s1  ; list[int]", f"_ = call.direct f{3-i}(%1)"]
            if i == 2: tail += ["index.set %1[%0], %0", "store.global g0, %1", "_ = call.rt pa_rc_dec(%1)"]
            f = self.module(body, tail + ["return none"]).funcs[0]
            f.index = i
            f.slot_tys = ["list[int]", "list[int]"]
            f.params = [ns["IRParam"](0, "list[int]")]
            m.funcs.append(f)
        manager = ns["AnalysisManager"]()
        caller = manager.ownership(m, 0)
        self.assertEqual(caller.kind, [ns["REF_OWNED"], ns["REF_BORROWED"], ns["REF_OWNED"]])
        self.assertTrue(caller.may_alias(0, 1))
        self.assertFalse(caller.may_alias(1, 2))
        self.assertTrue(caller.may_alias(2, 5))
        self.assertTrue(caller.local_read_only(2))
        self.assertEqual(caller.effects[:2], [ns["REF_ALL"]] * 2)
        self.assertEqual(manager.ownership(m, 1).params, [ns["REF_ALL"]])
        self.assertIs(manager.ownership(m, 0), caller)
        manager.invalidate(True)
        self.assertIsNot(manager.ownership(m, 0), caller)

    def test_reference_kinds_unknown_calls_and_multidefs(self):
        ns = self.ir
        m = self.module(["%0 = const.str #0  ; str", "%1 = mov %0  ; str",
                         "%2 = const.str #1  ; bytes", "%3 = load.slot s0  ; list[int]",
                         "%4 = const.int 0  ; int", "%4 = mov %3  ; list[int]",
                         "_ = call.rt opaque(%3)", "return none"])
        m.strings = [ns["IRString"]("a", 1), ns["IRString"]("b", 1)]
        m.str_bytes = [0, 1]
        m.funcs[0].slot_tys = ["list[int]"]
        info, = ns["ir_reference_graph"](m)
        self.assertEqual(info.kind, [ns["REF_IMMORTAL"], ns["REF_IMMORTAL"], ns["REF_UNKNOWN"],
                                     ns["REF_BORROWED"], ns["REF_UNKNOWN"]])
        self.assertEqual(info.slots, [ns["REF_ALL"]])
        self.assertFalse(info.local_read_only(3))

    def test_tuple_scalar_replacement_observers(self):
        ns = self.ir
        for extra in ("", "store.global g0, %2", "_ = call.rt unknown(%2)",
                      "_ = call.rt pa_rc_temp_take(%2)", "%9 = index.get %2[%1]  ; int"):
            with self.subTest(observer=extra):
                m = self.module(["%0 = const.int 1  ; int", "%1 = const.int 10  ; int",
                                 "%2 = tuple.new{%0, %1}  ; tuple[int, int]",
                                 "_ = call.rt pa_rc_temp(%2)", "jump bb1"],
                                ([extra] if extra else []) + ["%3 = index.get %2[%0]  ; int", "return %3"])
                replaced = ns["ir_replace_local_tuples"](m)
                self.assertEqual(replaced[0], int(not extra))
                if extra:
                    self.assertEqual(m.funcs[0].blocks[0].insts[2].op, "tuple.new")
                else:
                    self.check(m)
                    op = m.funcs[0].blocks[1].insts[0]
                    self.assertEqual((op.op, op.uses), ("mov", [1]))
                    self.assertEqual(len(m.funcs[0].blocks[0].insts), 3)

    def test_scalar_mixed_slots_and_trivial_join(self):
        ir = self.ir
        m = self.module(["%0 = const.int 3  ; int", "store.slot s0, %0", "store.slot s1, %0",
                         "%1 = slot.addr s1  ; ptr", "branch %0, bb1, bb2"],
                        ["_ = call.rt mutate(%1)", "store.slot s0, %0", "jump bb2"],
                        ["%2 = load.slot s0  ; int", "%3 = load.slot s1  ; int",
                         "%4 = bin.add %2, %3  ; int", "return %4"])
        f = m.funcs[0]
        f.slot_tys = ["int", "int", "list[int]"]
        plan = ir["ir_scalar_plan"](f, ir["FunctionAnalyses"](f))
        self.assertEqual(plan.promoted, [1, 0, 0])
        self.assertFalse(plan.phis[2])
        ir["ir_lower_scalar"](f, plan)
        self.check(m)
        self.assertEqual(f.blocks[2].insts[1].uses, [0, 3])
        self.assertEqual(f.blocks[2].insts[0].operands.slot, 1)
        self.assertEqual(plan.splits, 0)

    def test_scalar_keeps_machine_memory_patterns(self):
        ir = self.ir
        for extra in ("_ = call.rt pa_print_end()", "%3 = index.get %0, %0  ; int",
                      "%3 = load.global g0  ; int", "%3 = ptr.load %0  ; int"):
            with self.subTest(op=extra):
                m = self.module(["%0 = const.int 4  ; int", "store.slot s0, %0", "jump bb1"],
                                [extra, "%1 = load.slot s0  ; int", "branch %1, bb1, bb2"],
                                ["return %1"])
                f = m.funcs[0]
                original = f.blocks
                self.assertEqual(ir["ir_promote_scalars"](m), [0, 0, 0, 0])
                self.assertIs(f.blocks, original)
        m = self.module(["%0 = const.int 1  ; bool", "store.slot s0, %0",
                         "%1 = load.slot s0  ; bool", "return %1"])
        m.funcs[0].slot_tys = ["bool"]
        self.assertEqual(ir["ir_promote_scalars"](m), [1, 0, 0, 1])
        self.assertEqual(m.funcs[0].blocks[0].insts[-1].uses, [0])

    def test_scalar_loop_before_ssa_and_after_edge_copies(self):
        ir = self.ir
        def execute(blocks, phis=None, flow=None):
            values, slots = {}, {}
            pred, b = -1, 0
            for _ in range(200):
                if phis and phis[b]:
                    index = flow.pred[b].index(pred)
                    values.update({phi.dst: values[phi.inputs[index]] for phi in phis[b]})
                for ins in blocks[b].insts:
                    args = [values[v] for v in ins.uses]
                    if ins.op == "const.int": values[ins.dst] = int(ins.args)
                    elif ins.op == "store.slot": slots[ins.operands.slot] = args[0]
                    elif ins.op == "load.slot": values[ins.dst] = slots[ins.operands.slot]
                    elif ins.op == "mov": values[ins.dst] = args[0]
                    elif ins.op == "bin.sub": values[ins.dst] = args[0] - args[1]
                    elif ins.op == "return": return args[0]
                    elif ins.op in ("branch", "jump"):
                        targets = ir["ir_inst_bb_targets"](ins)
                        pred, b = b, targets[0 if not args or args[0] else 1]
                        break
                    else: self.fail(ins.op)
            self.fail("loop did not terminate")

        for n in range(12):
            m = self.module(["%0 = const.int 2  ; int", "%1 = const.int 7  ; int",
                             f"%2 = const.int {n}  ; int", "%3 = const.int 1  ; int",
                             "store.slot s0, %0", "store.slot s1, %1", "store.slot s2, %2", "jump bb1"],
                            ["%4 = load.slot s2  ; int", "branch %4, bb2, bb3"],
                            ["%5 = load.slot s0  ; int", "%6 = load.slot s1  ; int",
                             "store.slot s0, %6", "store.slot s1, %5", "%7 = bin.sub %4, %3  ; int",
                             "store.slot s2, %7", "jump bb1"],
                            ["%8 = load.slot s0  ; int", "return %8"])
            f = m.funcs[0]
            f.slot_tys = ["int"] * 3
            original = execute(f.blocks)
            self.assertEqual(original, 7 if n % 2 else 2)
            plan = ir["ir_scalar_plan"](f, ir["FunctionAnalyses"](f))
            self.assertEqual((plan.count, len(plan.phis[1])), (3, 3))
            self.assertEqual(execute(plan.blocks, plan.phis, plan.flow), original)
            ir["ir_lower_scalar"](f, plan)
            self.check(m)
            self.assertEqual(execute(f.blocks), original)
            self.assertEqual(f.vreg_size, 13)  # 9 inputs + 3 joins + one swap temporary

    def test_pruned_frontier_and_critical_edge(self):
        ir = self.ir
        m = self.module(["%0 = const.int 2  ; int", "store.slot s0, %0", "branch %0, bb2, bb1"],
                        ["%1 = const.int 9  ; int", "store.slot s0, %1", "jump bb2"],
                        ["%2 = load.slot s0  ; int", "return %2"])
        f = m.funcs[0]
        a = ir["FunctionAnalyses"](f)
        flow = a.normal()
        ids = ir["ir_idoms"](flow.dominators(), flow.reach)
        self.assertEqual(ids, [-1, 0, 0])
        df = ir["ir_frontiers"](flow.pred, flow.reach, ids)
        self.assertEqual(df, [[], [2], []])
        self.assertEqual(ir["ir_phi_sites"](df, [0, 1], [0, 0, 0]), [])
        plan = ir["ir_scalar_plan"](f, a)
        self.assertEqual(plan.count, 1)
        phi, = plan.phis[2]
        self.assertEqual(phi.inputs, [0, 1])
        self.assertEqual(plan.blocks[2].insts[0].uses, [phi.dst])
        ir["ir_verify_scalar"](f, plan)
        phi.inputs[0] = 1
        with self.assertRaisesRegex(ValueError, "non-dominating"):
            ir["ir_lower_scalar"](f, plan)
        self.assertEqual(f.blocks[0].insts[1].op, "store.slot")
        phi.inputs = [0]
        with self.assertRaisesRegex(ValueError, "missing phi input"):
            ir["ir_verify_scalar"](f, plan)
        phi.inputs = [0, 0]  # %0 dominates both edges but is stale on bb1.
        with self.assertRaisesRegex(ValueError, "wrong incoming"):
            ir["ir_verify_scalar"](f, plan)
        phi.inputs = [0, 1]
        ir["ir_lower_scalar"](f, plan)
        self.assertEqual(plan.splits, 1)
        self.assertEqual(ir["ir_inst_bb_targets"](f.blocks[0].insts[-1]), [3, 1])
        self.assertEqual([(x.op, x.uses) for x in f.blocks[3].insts], [("mov", [0]), ("jump", [])])
        self.assertEqual(f.blocks[1].insts[-2].uses, [1])
        self.assertFalse(any(i.op.endswith(".slot") for b in f.blocks for i in b.insts))
        self.check(m)

    def test_scalar_memory_boundaries(self):
        ir = self.ir
        for reason in ("address", "writeback", "parameter", "closure", "owned", "tag", "suspend",
                       "handler", "alias", "type", "overwrite", "before_store"):
            with self.subTest(reason=reason):
                m = self.module(["%0 = const.int 4  ; int", "store.slot s0, %0",
                                 "%1 = load.slot s0  ; int", "return %1"])
                f = m.funcs[0]
                rows = f.blocks[0].insts
                if reason == "address": rows.insert(1, ir["ir_parse_inst"]("%2 = slot.addr s0"))
                if reason == "writeback": rows[0].rw_slot = 0
                if reason == "parameter": f.params.append(ir["IRParam"](0, "int"))
                if reason == "closure": f.closure_flag = 2
                if reason == "owned": f.frame.owned = [1]
                if reason == "tag": f.frame.unknown = [1]
                if reason == "suspend": rows.insert(0, ir["ir_parse_inst"]("%2 = gen.state"))
                if reason == "handler": f.handler_flag = 1
                if reason == "alias": f.slot_tys[0] = "unknown"
                if reason == "type": rows[0].typ = "float"
                if reason == "overwrite": rows[2].dst = 0
                if reason == "before_store": rows[1], rows[2] = rows[2], rows[1]
                self.assertEqual(ir["ir_promote_scalars"](m), [0, 0, 0, 0])
        m = self.module(["%0 = const.int 1  ; int", "branch %0, bb1, bb2"],
                        ["store.slot s0, %0", "jump bb2"],
                        ["%1 = load.slot s0  ; int", "return %1"])
        self.assertEqual(ir["ir_promote_scalars"](m)[0], 0)

    def test_parallel_copy_permutations(self):
        from itertools import permutations
        copy, verify = self.ir["ir_parallel_copies"], self.ir["ir_verify_copies"]
        ds = list(range(5))
        for ss in permutations(ds):
            steps = copy(ds, list(ss), 5)
            verify(ds, list(ss), 5, steps)
            values = {i: i + 30 for i in ds}
            for d, s in steps:
                values[d] = values[s]
            self.assertEqual([values[d] for d in ds], [s + 30 for s in ss])
        self.assertEqual(copy([0], [0], 1), [])
        self.assertEqual(len(copy([0, 1], [1, 0], 2)), 3)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            copy([0, 0], [1, 2], 3)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            verify([0, 1], [1, 0], 2, [[0, 1], [1, 0]])
        with self.assertRaisesRegex(ValueError, "unrelated"):
            verify([0], [1], 3, [[2, 1], [0, 1]])

    def test_analysis_policy_and_invalidation(self):
        m = self.module(["%0 = const.int 1", "_ = call.rt stop()"], ["return %0"])
        cache = self.ir["AnalysisManager"]()
        facts = cache.function(m.funcs[0])
        default = facts.normal()
        policy = ["stop"]
        stopped = facts.flow(policy)
        policy.clear()
        self.assertEqual(default.succ, [[1], []])
        self.assertEqual(stopped.reach, [1, 0])
        self.assertIs(facts.flow(["stop"]), stopped)
        self.assertIsNot(default, stopped)
        before = (facts.use_def(), facts.slots(), facts.liveness())
        self.assertEqual(before[2].live_out, [[0], []])
        cache.invalidate(True)
        self.assertIs(facts.normal(), default)
        for old, new in zip(before, (facts.use_def(), facts.slots(), facts.liveness())):
            self.assertIsNot(old, new)
        cache.invalidate(False)
        self.assertIsNot(cache.function(m.funcs[0]), facts)
        replacement = self.module(["return"]).funcs[0]
        self.assertIs(cache.function(replacement).func, replacement)
        cache.meter.force = True
        self.assertIsNot(facts.normal(), facts.normal())
        self.assertIsNot(facts.use_def(), facts.use_def())

    def test_dominance_loops_and_backward_liveness(self):
        m = self.module(["%0 = const.int 0", "jump bb1"],
                        ["branch %0, bb2, bb3"],
                        ["%0 = bin.add %0, %0", "jump bb1"],
                        ["return %0"], ["jump bb4"])
        cache = self.ir["FunctionAnalyses"](m.funcs[0])
        cfg = cache.normal()
        dom = cfg.dominators()
        self.assertIs(dom, cfg.dominators())
        self.assertTrue(self.ir["ir_dominates"](dom, 1, 3))
        self.assertFalse(self.ir["ir_dominates"](dom, 2, 3))
        self.assertFalse(self.ir["ir_dominates"](dom, 4, 4))
        bodies, found = cfg.loops()
        self.assertEqual((found, bodies[1]), (1, [0, 1, 1, 0, 0]))
        self.assertIs(cfg.loops()[0], bodies)
        live = cache.liveness()
        self.assertEqual(live.live_in, [[], [0], [0], [0], []])
        self.assertEqual(live.live_out, [[0], [0], [0], [], []])
        self.assertEqual(cache.use_def().uses[0], 4)
        chain = self.module(*([["%0 = const.int 1"]] * 65 + [["return %0"]]))
        long_dom = self.ir["FunctionAnalyses"](chain.funcs[0]).normal().dominators()
        for head in (0, 63, 64, 65):
            self.assertTrue(self.ir["ir_dominates"](long_dom, head, 65))
        self.assertFalse(self.ir["ir_dominates"](long_dom, 65, 64))

    def test_recursive_call_effects(self):
        m = self.module(["_ = call.direct f1()", "return none"])
        for rows in (["_ = call.direct f2()"], ["_ = call.direct f1()", "store.global g0, %1"],
                     ["return none"], ["_ = call %0()"], ["_ = call.direct f99()"]):
            func = self.module(rows).funcs[0]
            func.index = len(m.funcs)
            m.funcs.append(func)
        cache = self.ir["AnalysisManager"]()
        graph = cache.direct_calls(m)
        self.assertIs(cache.direct_calls(m), graph)
        self.assertEqual(graph.recursive, [0, 1, 1, 0, 0, 0])
        for fi in (0, 1, 2):
            self.assertTrue(graph.effects[fi] & self.ir["IR_EFFECT_GLOBAL_WRITE"])
        self.assertEqual(graph.effects[3], 0)
        for fi in (4, 5):
            self.assertTrue(graph.effects[fi] & self.ir["IR_EFFECT_UNKNOWN_CALL"])
        cache.invalidate(True)
        self.assertIsNot(cache.direct_calls(m), graph)

    def test_function_analyses(self):
        m = self.module(["%0 = slot.addr s0", "%1 = mov %0", "%2 = slot.addr s1",
                         "_ = call.rt external(%1)", "return %2"])
        f = m.funcs[0]
        f.slot_tys.append("int")
        cache = self.ir["FunctionAnalyses"](f)
        a = cache.slots()
        self.assertIs(a, cache.slots())
        self.assertTrue(a.may_alias(0, 1))
        self.assertFalse(a.may_alias(1, 2))
        self.assertTrue(a.may_alias(1, 99))
        self.assertEqual(a.escaped, [1, 1])
        self.assertEqual(cache.use_def().uses[1], 1)
        del f.blocks[0].insts[3]
        cache.invalidate()
        self.assertEqual(cache.slots().escaped, [0, 1])
        self.assertEqual(cache.use_def().uses[1], 0)

    def test_cfg_policy_and_indirect_writes(self):
        m = self.module(["%0 = slot.addr s0", "%1 = const.int 0", "ptr.store %0[%1] = %1",
                         "_ = call.rt pa_raise()"], ["return"])
        f = m.funcs[0]
        self.assertTrue(self.ir["ir_slot_effects"](f).unsafe(0))
        cfg = self.ir["ir_normal_cfg"]
        self.assertEqual(cfg(f, ["pa_raise"])[2], [1, 0])
        self.assertEqual(cfg(f, [])[2], [1, 1])

    def test_stale_structured_operands_and_invalid_references(self):
        m = self.module(["%0 = load.slot s0", "return %0"])
        m.funcs[0].blocks[0].insts[0].operands.slot = 2
        with self.assertRaisesRegex(ValueError, "stale structured operands"):
            self.check(m)
        for body, reason in (("load.global g0", "invalid global"),
                             ("const.str #0", "invalid string literal"),
                             ("call.direct f1()", "invalid function")):
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, reason):
                self.check(self.module(["%0 = " + body, "return %0"]))

    def test_bad_shape(self):
        for text, reason in [("jump bb1", "invalid target"), ("branch 1, bb0, bb0", "condition"),
                             ("%0 = load.slot s1", "invalid slot"), ("store.slot s0, 0", "store source"),
                             ("return %0", "use before definition")]:
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, reason):
                self.check(self.module([text]))
        m = self.module(["%0 = const.int 1", "return %0"])
        self.check(m)
        m.funcs[0].blocks[0].insts[1].args = "%1"
        with self.assertRaisesRegex(ValueError, "stale register uses"):
            self.check(m)

    def test_non_dominating_and_alias_release(self):
        m = self.module(["%0 = const.int 1", "branch %0, bb1, bb2"],
                        ["%1 = const.int 1", "jump bb2"], ["return %1"])
        with self.assertRaisesRegex(ValueError, "non-dominating"):
            self.check(m)
        m = self.module(["%0 = call.rt pa_handler_push()", "store.slot s0, %0", "jump bb1"],
                        ["%1 = load.slot s0", "_ = call.rt pa_handler_leave(%0)",
                         "_ = call.rt pa_handler_discard(%1)"])
        with self.assertRaisesRegex(ValueError, "released twice"):
            self.check(m)

    def test_slot_ownership_transitions(self):
        import ast
        import units
        # Run the actual Lower record without loading a compiler or recreating its policy.
        src = Path(units.manifest.source_path("lower_base.py"))
        tree = ast.parse(src.read_text(encoding="utf8"))
        tree.body = [node for node in tree.body if isinstance(node, ast.ClassDef)
                     and node.name == "SlotOwnership"]
        namespace = {}
        exec(compile(tree, str(src), "exec"), namespace)
        owner = namespace["SlotOwnership"]()
        owner.allocate()
        owner.mark_dynamic(0)
        owner.acquire(0)
        owner.check(1, 0)
        owner.refine(0)
        owner.check(1, 0)
        self.assertEqual((owner.acquired, owner.dynamic, owner.refined), ([0], [1], [0]))
        owner.acquire(0)
        with self.assertRaisesRegex(ValueError, "inconsistent refined"):
            owner.check(1, 0)
        owner.borrow(1)
        with self.assertRaisesRegex(ValueError, "invalid borrowed"):
            owner.check(1, 0)


    def test_frame_and_block_identity(self):
        m = self.module(["return"])
        f = m.funcs[0]
        f.blocks[0].number = 7
        with self.assertRaisesRegex(ValueError, "invalid block"):
            self.check(m)
        self.ir["ir_replace_blocks"](f, f.blocks)
        self.check(m)
        f.frame.owned = [2]
        with self.assertRaisesRegex(ValueError, "ownership bit"):
            self.check(m)


class StructuredIrInstTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import units
        cls.ir = units.manifest.load_ir_reference()

    def parse(self, text):
        return self.ir["ir_parse_inst"](text)

    def test_operand_defaults_and_empty_instruction(self):
        ops = self.ir["IROperands"]()
        for field in ("slot", "global_id", "literal", "target", "target2", "function"):
            self.assertEqual(getattr(ops, field), -1)
        self.assertEqual((ops.immediate, ops.symbol), ("", ""))
        inst = self.ir["IRInst"]()
        self.assertIsInstance(inst.operands, self.ir["IROperands"])
        self.assertEqual(inst.uses, [])
        self.assertEqual((inst.operands.slot, inst.operands.global_id,
                          inst.operands.literal, inst.operands.target,
                          inst.operands.target2, inst.operands.function),
                         (-1, -1, -1, -1, -1, -1))
        self.assertEqual((inst.operands.immediate, inst.operands.symbol), ("", ""))

    def test_slot_and_global_operands(self):
        slot_load = self.parse("%0 = load.slot s2")
        self.assertEqual(slot_load.uses, [])
        self.assertEqual(slot_load.operands.slot, 2)
        self.assertEqual(slot_load.operands.global_id, -1)
        slot_store = self.parse("store.slot s7, %0")
        self.assertEqual(slot_store.uses, [0])
        self.assertEqual(slot_store.operands.slot, 7)
        slot_addr = self.parse("%1 = slot.addr s4")
        self.assertEqual(slot_addr.uses, [])
        self.assertEqual(slot_addr.operands.slot, 4)
        global_load = self.parse("%2 = load.global g3")
        self.assertEqual(global_load.uses, [])
        self.assertEqual(global_load.operands.global_id, 3)
        self.assertEqual(global_load.operands.slot, -1)
        global_store = self.parse("store.global g5, %2")
        self.assertEqual(global_store.uses, [2])
        self.assertEqual(global_store.operands.global_id, 5)

    def test_constant_operands_preserve_spelling(self):
        neg = self.parse("%0 = const.int -42")
        self.assertEqual(neg.uses, [])
        self.assertEqual(neg.operands.immediate, "-42")
        self.assertEqual(neg.operands.literal, -1)
        self.assertEqual(neg.operands.slot, -1)
        zero = self.parse("%1 = const.int 0")
        self.assertEqual(zero.operands.immediate, "0")
        text = self.parse("%2 = const.str #7")
        self.assertEqual(text.uses, [])
        self.assertEqual(text.operands.literal, 7)
        self.assertEqual(text.operands.immediate, "")
        zero_lit = self.parse("%3 = const.str #0")
        self.assertEqual(zero_lit.operands.literal, 0)

    def test_call_and_control_flow_operands(self):
        direct = self.parse("%0 = call.direct f9(%1, %2)")
        self.assertEqual(direct.operands.function, 9)
        self.assertEqual(direct.uses, [1, 2])
        rt = self.parse("_ = call.rt pa_rc_inc(%3)")
        self.assertEqual(rt.operands.symbol, "pa_rc_inc")
        self.assertEqual(rt.uses, [3])
        rt0 = self.parse("%4 = call.rt pa_rc_mark()")
        self.assertEqual(rt0.operands.symbol, "pa_rc_mark")
        self.assertEqual(rt0.uses, [])
        jump = self.parse("jump bb3")
        self.assertEqual((jump.operands.target, jump.operands.target2), (3, -1))
        self.assertEqual(jump.uses, [])
        branch = self.parse("branch %5, bb1, bb2")
        self.assertEqual((branch.operands.target, branch.operands.target2), (1, 2))
        self.assertEqual(branch.uses, [5])

    def test_clone_copies_operand_payloads(self):
        ins = self.parse("%0 = call.direct f4(%1, %2)")
        clone = self.ir["ir_inst_clone"](ins)
        self.assertIsNot(clone, ins)
        self.assertIsNot(clone.uses, ins.uses)
        self.assertIsNot(clone.operands, ins.operands)
        self.assertEqual(clone.uses, [1, 2])
        self.assertEqual(clone.operands.function, 4)
        self.assertEqual(clone.args, ins.args)
        clone.uses.append(99)
        clone.operands.function = 12
        clone.operands.symbol = "changed"
        self.assertEqual(ins.uses, [1, 2])
        self.assertEqual(ins.operands.function, 4)
        self.assertEqual(ins.operands.symbol, "")
        self.assertEqual(self.ir["ir_inst_render"](clone),
                         self.ir["ir_inst_render"](ins))

    def test_rewrite_clears_stale_operands(self):
        ins = self.parse("%0 = load.slot s3")
        self.assertEqual(ins.operands.slot, 3)
        self.ir["ir_inst_set"](ins, 0, 0, "load.global", "g7")
        self.assertEqual(self.ir["ir_inst_render"](ins), "%0 = load.global g7")
        self.assertEqual(ins.operands.global_id, 7)
        self.assertEqual(ins.operands.slot, -1)
        self.assertEqual(ins.uses, [])
        self.ir["ir_inst_set"](ins, 0, 0, "const.int", "-9")
        self.assertEqual(ins.operands.immediate, "-9")
        self.assertEqual(ins.operands.global_id, -1)
        self.assertEqual(ins.operands.literal, -1)
        self.ir["ir_inst_set"](ins, 0, 0, "const.str", "#4")
        self.assertEqual(ins.operands.literal, 4)
        self.assertEqual(ins.operands.immediate, "")
        self.ir["ir_inst_set"](ins, 0, 1, "call.rt", "pa_rc_inc(%6)")
        self.assertEqual(ins.operands.symbol, "pa_rc_inc")
        self.assertEqual(ins.uses, [6])
        self.assertEqual(ins.operands.literal, -1)
        self.ir["ir_inst_set"](ins, 0, 0, "branch", "%6, bb2, bb3")
        self.assertEqual((ins.operands.target, ins.operands.target2), (2, 3))
        self.assertEqual(ins.operands.symbol, "")
        self.assertEqual(ins.uses, [6])
        refreshed = self.parse("%0 = load.slot s1")
        refreshed.args = "s5"
        self.ir["ir_inst_refresh"](refreshed)
        self.assertEqual(refreshed.operands.slot, 5)
        refreshed.op = "call.rt"
        refreshed.args = "pa_rc_dec(%8)"
        self.ir["ir_inst_refresh"](refreshed)
        self.assertEqual(refreshed.operands.slot, -1)
        self.assertEqual(refreshed.operands.symbol, "pa_rc_dec")
        self.assertEqual(refreshed.uses, [8])
        self.assertEqual(self.ir["ir_inst_render"](refreshed),
                         "%0 = call.rt pa_rc_dec(%8)")

    def test_instruction_text_roundtrip(self):
        samples = [
            "%0 = load.slot s2",
            "store.slot s7, %0",
            "%1 = slot.addr s4",
            "%2 = load.global g3",
            "store.global g5, %2",
            "%3 = const.int -42",
            "%4 = const.str #7",
            "%5 = call.direct f9(%3, %4)",
            "_ = call.rt pa_rc_inc(%5)",
            "%6 = call.rt pa_rc_mark()",
            "jump bb3",
            "branch %5, bb1, bb2",
            "return %5",
        ]
        for text in samples:
            with self.subTest(text=text):
                ins = self.parse(text)
                self.assertEqual(self.ir["ir_inst_render"](ins), text)

class PlanningTests(unittest.TestCase):
    def compile_plan(self, text):
        import ast
        import units
        from unittest.mock import patch
        def inputs(_workers):
            yield "test", ast.parse(text), text.splitlines(keepends=True)
        with patch.object(units, "sources", inputs):
            return units.plan(8)[0]

    def test_body_signature_and_global_dependencies(self):
        text = ("OFFSET: int = 11\n"
                "def target(x: int) -> int:\n    return x + OFFSET\n"
                "def caller() -> int:\n    return target(3)\n"
                "def spare() -> int:\n    return 20\n")
        old = self.compile_plan(text)
        body = self.compile_plan(text.replace("x + OFFSET", "x - OFFSET"))
        self.assertEqual([a.owned for a,b in zip(old, body) if a != b],
                         [a.owned for a in old if "target" in a.owned])
        sig = self.compile_plan(text.replace("x: int", "x: float"))
        for a,b in zip(old, sig):
            self.assertEqual(a != b, "target" in a.owned + a.imports)
        self.assertEqual(old[1:], self.compile_plan(text.replace("11", "17"))[1:])
        for unit in old[1:]:
            self.assertEqual(b"OFFSET: int" in unit.source, "target" in unit.owned)

    def test_layout_and_nested_scope(self):
        source = ("class Item:\n    def __init__(self, value: int) -> None:\n"
                  "        self.x = value\n    def get(self) -> int:\n        return self.x\n"
                  "def wrap() -> int:\n    def inner() -> int:\n        return 1\n    return inner()\n")
        plan = self.compile_plan(source)
        self.assertIn("Item___init__", plan[0].owned)
        for unit in plan:
            self.assertIn(b"    x: int\n", unit.source)
            self.assertEqual("wrap" in unit.owned, "inner" in unit.owned)
        self.assertEqual(sum("wrap" in t.owned for t in plan), 1)

    def test_invalid_interface_rejected(self):
        with self.assertRaisesRegex(ValueError, "signature"):
            self.compile_plan("def ambiguous(x) -> int:\n    return x\n")
        with self.assertRaisesRegex(ValueError, "explicit field type"):
            self.compile_plan("class A:\n    def __init__(self) -> None:\n        self.x = f()\n")

    def test_assembler_contract(self):
        import objects
        with self.assertRaisesRegex(ValueError, "seed ABI"):
            objects.split(b"no labels", objects.ENTRY)
        with self.assertRaisesRegex(ValueError, "seed ABI"):
            objects.split(objects.ENTRY * 2, objects.ENTRY)
        with self.assertRaisesRegex(ValueError, "debug"):
            objects.debug_table(b".Ldbg_entries:\n\t.quad .LdbgStart2\n", {b"0"}, 1)

    def test_cache_and_object_integrity(self):
        import parallel
        import units
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            objdir = root / "bootstrap/objects"
            objdir.mkdir(parents=True)
            ctx = parallel.Build(objdir, root/"seed", root/"as", {}, b"build", 2)
            unit = units.Unit(0, b"def f() -> int:\n    return 1\n", ("f",), ())
            def fake_run(cmd, **kw):
                if cmd[0] == ctx.seed:
                    (kw["cwd"] / "native.s").write_bytes(b"example")
                elif cmd[0] == ctx.assembler:
                    Path(cmd[-1]).write_bytes(b"assembled")
                else:
                    self.fail("corrupt input should never reach the linker")
            with patch.object(parallel.subprocess, "run", fake_run), patch.object(
                    parallel.objects, "assemble_unit", return_value=(b"body", "layout")):
                record = ctx.compile(unit)
                self.assertTrue(ctx.compile(unit)["hit"])
                path = objdir / "unit-000/code.o"
                path.write_bytes(b"corrupt")
                with self.assertRaisesRegex(ValueError, "object changed"):
                    parallel.link(root, {"units": [record]}, {}, "cc")
                self.assertFalse(ctx.compile(unit)["hit"])
                (path.parent/"record.json").write_text("not JSON")
                self.assertFalse(ctx.compile(unit)["hit"])
                ctx.key = b"new toolchain"
                self.assertFalse(ctx.compile(unit)["hit"])


    def test_inconsistent_units_rejected(self):
        import parallel
        with self.assertRaisesRegex(ValueError, "reordered"):
            parallel.validate_objects([dict(unit=1, layout="b")])
        with self.assertRaisesRegex(ValueError, "ABI"):
            parallel.validate_objects([dict(unit=0, layout="x"), dict(unit=1, layout="y")])

    def test_parallel_headers_and_serial_match(self):
        import ast
        import units
        text = "def foo(n: int) -> int:\n    return n + 1\n" + "# filler\n"*16000
        text += "def bar(n: int) -> int:\n    return foo(n)\n"
        def headers(workers):
            return [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, workers).body]
        self.assertEqual(headers(1), headers(2))

    def test_plan_cache_matches_uncached_compiler_tree(self):
        import ast
        import units
        text = "def foo(n: int) -> int:\n    return n + 1\n" + "# filler\n" * 16000
        text += "def bar(n: int) -> int:\n    return foo(n)\n"
        ref = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
               for fn in units.compiler_tree(text, 1).body]
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)
            cold = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, 1, cache_dir=cache).body]
            warm = [(fn.lineno, fn.end_lineno, ast.unparse(fn.args), ast.unparse(fn.returns))
                    for fn in units.compiler_tree(text, 1, cache_dir=cache).body]
            self.assertEqual(cold, ref)
            self.assertEqual(warm, ref)

    def test_plan_cache_preserves_module_renamer_in_bodies(self):
        import collections
        from unittest.mock import patch
        import units
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "src"
            src.mkdir()
            (src / "mod_a.py").write_text(
                "def helper() -> int:\n    return 1\n"
                "def call_a() -> int:\n    return helper()\n",
                encoding="utf-8",
            )
            (src / "mod_cmp.py").write_text(
                "def helper() -> int:\n    return 2\n",
                encoding="utf-8",
            )
            modules = collections.OrderedDict([
                ("mod_a", dict(file="mod_a.py", tag="ma")),
                ("mod_cmp", dict(file="mod_cmp.py", tag="cmp", dedupe_shadowed=True)),
            ])
            layers = collections.OrderedDict([
                ("L5_full", dict(modules=["mod_a", "mod_cmp"], driver="full", bare_deps={})),
            ])
            drivers = collections.OrderedDict([
                ("full", dict(modes=[("full", [])], lines=[
                    "",
                    "def main() -> int:",
                    "    return @mod_a.call_a@() + helper()",
                ])),
            ])
            with patch.object(units.splice, "SELFHOST", str(src)), \
                 patch.dict(units.splice.MODULES, modules, clear=True), \
                 patch.dict(units.splice.LAYERS, layers, clear=True), \
                 patch.dict(units.splice.DRIVERS, drivers, clear=True):
                ref_units, ref_digest = units.plan(2, 1)
                cache = root / "plan-cache"
                cold_units, cold_digest = units.plan(2, 1, cache_dir=cache)
                warm_units, warm_digest = units.plan(2, 1, cache_dir=cache)
            self.assertEqual(cold_digest, ref_digest)
            self.assertEqual(warm_digest, ref_digest)
            self.assertEqual(cold_units, ref_units)
            self.assertEqual(warm_units, ref_units)
            combined = b"".join(u.source for u in cold_units)
            self.assertIn(b"return helper_ma()", combined)


class SharedSemanticModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import units
        cls.rules = units.manifest.load_ir_reference()

    def model(self):
        return self.rules["SemanticModel"]()

    def test_semantic_model_state_isolation(self):
        a = self.model()
        b = self.model()
        for name in ("types", "functions", "variables", "param_names", "param_meta",
                     "context_functions", "context_names", "evidence", "fills", "applied"):
            self.assertIsNot(getattr(a, name), getattr(b, name), name)
        a.types.intern("list[int]")
        a.functions.extend(["f"])
        a.variables.extend(["v"])
        a.param_names[7] = ["x"]
        a.param_meta[7] = [0]
        a.context_functions.add(3)
        a.context_names.add("ctx")
        a.evidence.observe(1, 0, 2)
        a.record_fill(5, "x", "int")
        a.applied.append(9)
        self.assertEqual(b.types.ids, {})
        self.assertEqual(b.types.nodes, [])
        self.assertEqual(b.functions.first, {})
        self.assertEqual(b.functions.counts, {})
        self.assertEqual(b.functions.cursor, 0)
        self.assertEqual(b.variables.first, {})
        self.assertEqual(b.variables.counts, {})
        self.assertEqual(b.variables.cursor, 0)
        self.assertEqual(b.param_names, {})
        self.assertEqual(b.param_meta, {})
        self.assertEqual(b.context_functions, set())
        self.assertEqual(b.context_names, set())
        self.assertEqual(b.evidence.positions, [])
        self.assertEqual(b.evidence.index, {})
        self.assertEqual(b.evidence.rejected, set())
        self.assertEqual(b.fills, {})
        self.assertEqual(b.applied, [])
        self.assertEqual(b.lookup_fill(5, "x"), "")
        b.variables.extend(["w"])
        self.assertEqual(b.variables.first, {"w": 0})
        self.assertEqual(a.variables.first, {"v": 0})

    def test_binding_index_dual_bases_duplicates_and_append(self):
        BindingIndex = self.rules["BindingIndex"]
        functions = BindingIndex(1)
        variables = BindingIndex(0)
        self.assertEqual((functions.base, functions.cursor), (1, 0))
        self.assertEqual((variables.base, variables.cursor), (0, 0))
        functions.extend(["f", "f", "g"])
        self.assertEqual(functions.cursor, 3)
        self.assertEqual(functions.first, {"f": 1, "g": 3})
        self.assertEqual(functions.counts, {"f": 2, "g": 1})
        functions.extend(["f", "f", "g", "f", "h", "g"])
        self.assertEqual(functions.cursor, 6)
        self.assertEqual(functions.first, {"f": 1, "g": 3, "h": 5})
        self.assertEqual(functions.counts, {"f": 3, "g": 2, "h": 1})
        self.assertEqual(functions.lookup(["f", "f", "g", "f", "h", "g"], "f"), 1)
        self.assertEqual(functions.lookup(["f", "f", "g", "f", "h", "g"], "g"), 3)
        self.assertEqual(functions.lookup(["f", "f", "g", "f", "h", "g"], "missing"), -1)
        functions.extend(["f", "f", "g", "f", "h", "g", "i"])
        self.assertEqual(functions.first["i"], 7)
        self.assertEqual(functions.cursor, 7)
        variables.extend(["v", "v"])
        self.assertEqual(variables.first, {"v": 0})
        self.assertEqual(variables.counts, {"v": 2})
        self.assertEqual(variables.cursor, 2)
        self.assertEqual(variables.lookup(["v", "v"], "v"), 0)
        variables.extend(["v", "v", "v", "w"])
        self.assertEqual(variables.first, {"v": 0, "w": 3})
        self.assertEqual(variables.counts, {"v": 3, "w": 1})
        self.assertEqual(variables.cursor, 4)
        fresh = BindingIndex(2)
        self.assertEqual(fresh.lookup(["a", "a"], "a"), 2)
        self.assertEqual(fresh.cursor, 2)
        self.assertEqual(fresh.counts, {"a": 2})

    def test_module_local_declaration_ownership(self):
        a, b = self.model(), self.model()
        decl = a.c_imports.add("lib.f", "iC01ii", "first")
        decl.params.append("callback")
        self.assertEqual(a.c_imports.has_callback, 1)
        with self.assertRaisesRegex(ValueError, "duplicate cimport"):
            a.c_imports.add("lib.f", "i", "bad")
        b.c_imports.add("lib.f", "i", "second")
        self.assertEqual(b.c_imports.has_callback, 0)
        self.assertEqual(b.c_imports.rows[0].params, [])
        self.assertEqual(a.c_imports.rows[a.c_imports.index["lib.f"]].value, "first")
        self.assertEqual(len(a.c_imports.rows), 1)

    def test_cdeclarations_stdlib_default_is_empty(self):
        table = self.rules["CDeclarations"]()
        self.assertEqual(table.stdlib, "")
        table.stdlib = "/tmp/std"
        self.assertEqual(self.rules["CDeclarations"]().stdlib, "")

    def test_layout_padding_union_and_packed(self):
        for union, packed, offsets, size, alignment in (
            (0, 0, [0, 4, 8], 12, 4), (1, 0, [0, 0, 0], 4, 4),
            (0, 1, [0, 1, 5], 6, 1), (1, 1, [0, 0, 0], 4, 1),
        ):
            layout = self.rules["CLayout"]("Record", union, packed)
            layout.append_field("tag", "bool", "B", 1, 1)
            layout.append_field("count", "int", "d", 4, 4)
            layout.append_field("tail", "bool", "B", 1, 1)
            layout.finish()
            self.assertEqual([f.offset for f in layout.fields], offsets)
            self.assertEqual((layout.size, layout.align), (size, alignment))

    def test_tuple_elements_do_not_mutate_the_type(self):
        types = self.model().types
        text = "tuple[func(int, str) -> int, tuple[str, int]]"
        fields = types.tuple_elements(text)
        fields[0] = "unknown"
        self.assertEqual(types.tuple_elements(text), ["func(int, str) -> int", "tuple[str, int]"])
        self.assertEqual(types.tuple_elements("tuple"), [])
        self.assertEqual(types.tuple_elements("tuple[]"), [])
        self.assertEqual(types.tuple_elements("tuple[int, ...]"), ["int", "..."])

    def test_structured_container_queries_match_lower_semantics(self):
        types = self.rules["TypeContext"]()
        self.assertEqual(types.list_element("list[int]"), "int")
        self.assertEqual(types.list_element("list[tuple[int, str]]"), "tuple[int, str]")
        self.assertEqual(types.list_element("list"), "")
        self.assertEqual(types.list_element("list[]"), "")
        self.assertEqual(types.list_element("list[int, str]"), "")
        self.assertEqual(types.list_element("dict[str, int]"), "")
        self.assertEqual(types.dict_key("dict[str, int]"), "str")
        self.assertEqual(types.dict_value("dict[str, int]"), "int")
        self.assertEqual(types.dict_key("dict[str, tuple[int, list[bool]]]"), "str")
        self.assertEqual(types.dict_value("dict[str, tuple[int, list[bool]]]"),
                         "tuple[int, list[bool]]")
        self.assertEqual(types.dict_key("dict"), "")
        self.assertEqual(types.dict_value("dict[]"), "")
        self.assertEqual(types.dict_key("dict[str]"), "")
        self.assertEqual(types.dict_value("dict[str, int, bool]"), "")
        self.assertEqual(types.dict_key("list[int]"), "")
        self.assertEqual(types.dict_value("set[int]"), "")
        self.assertEqual(types.set_element("set[int]"), "int")
        self.assertEqual(types.set_element("set[tuple[int, str]]"), "tuple[int, str]")
        self.assertEqual(types.set_element("set"), "unknown")
        self.assertEqual(types.set_element("set[]"), "")
        self.assertEqual(types.set_element("set[int, str]"), "")
        self.assertEqual(types.set_element("list[int]"), "")

    def test_tuple_element_bounds_variadic_and_fixed_queries(self):
        types = self.rules["TypeContext"]()
        fixed = "tuple[int, str, list[bool]]"
        self.assertEqual(types.tuple_element(fixed, 0), "int")
        self.assertEqual(types.tuple_element(fixed, 1), "str")
        self.assertEqual(types.tuple_element(fixed, 2), "list[bool]")
        self.assertEqual(types.tuple_element(fixed, 3), "unknown")
        self.assertEqual(types.tuple_element(fixed, -1), "unknown")
        self.assertEqual(types.tuple_element("tuple[int, ...]", 0), "int")
        self.assertEqual(types.tuple_element("tuple[int, ...]", 7), "int")
        self.assertEqual(types.tuple_element("tuple[tuple[int, str], ...]", 4),
                         "tuple[int, str]")
        self.assertEqual(types.tuple_element("tuple", 0), "unknown")
        self.assertEqual(types.tuple_element("tuple[]", 0), "unknown")
        self.assertEqual(types.tuple_element("list[int]", 0), "unknown")
        self.assertTrue(types.tuple_unchecked(fixed, 0))
        self.assertTrue(types.tuple_unchecked(fixed, 2))
        self.assertFalse(types.tuple_unchecked(fixed, 3))
        self.assertFalse(types.tuple_unchecked(fixed, -1))
        self.assertFalse(types.tuple_unchecked("tuple[int, ...]", 0))
        self.assertFalse(types.tuple_unchecked("tuple[int, ...]", 9))
        self.assertFalse(types.tuple_unchecked("tuple", 0))
        self.assertFalse(types.tuple_unchecked("list[int]", 0))
        self.assertEqual(types.tuple_variadic_element("tuple[int, ...]"), "int")
        self.assertEqual(types.tuple_variadic_element("tuple[list[str], ...]"), "list[str]")
        self.assertEqual(types.tuple_variadic_element("tuple[int, str]"), "unknown")
        self.assertEqual(types.tuple_variadic_element("tuple[int, str, ...]"), "unknown")
        self.assertEqual(types.tuple_variadic_element("tuple"), "unknown")
        self.assertEqual(types.tuple_variadic_element("tuple[]"), "unknown")
        self.assertEqual(types.tuple_variadic_element("list[int]"), "unknown")
        self.assertFalse(types.tuple_unchecked("tuple[..., int]", 0))
        self.assertEqual(types.tuple_element("tuple[..., int]", 0), "unknown")
        self.assertFalse(types.tuple_unchecked("tuple[ ]", 0))

    def test_tuple_descriptor_records_fixed_and_variadic_facts(self):
        types = self.rules["TypeContext"]()
        fixed = types.resolve("tuple[int, str]")
        self.assertTrue(fixed.tuple_fixed)
        self.assertFalse(fixed.tuple_variadic)
        variadic = types.resolve("tuple[int, ...]")
        self.assertFalse(variadic.tuple_fixed)
        self.assertTrue(variadic.tuple_variadic)
        empty = types.resolve("tuple[]")
        self.assertFalse(empty.tuple_fixed)
        self.assertFalse(empty.tuple_variadic)
        self.assertFalse(types.resolve("tuple[..., int]").tuple_fixed)
        self.assertFalse(types.resolve("tuple[int, str, ...]").tuple_variadic)

    def test_unresolved_callback_is_still_callable(self):
        types = self.model().types
        pending = types.resolve("func(int, int) -> ")
        self.assertGreaterEqual(pending.result, 0)
        self.assertEqual(types.nodes[pending.result].text, "")
        self.assertEqual(types.resolve("int").result, -1)

    def test_call_snapshot_is_distinct_from_abi(self):
        model = self.model()
        model.declare("outer", 1, 0, False, ["int"], "unknown", False)
        model.declare("nested", 3, 1, True, [], "generator[unknown]", False)
        model.refine_call(0, "None")
        self.assertEqual(model.call_type(0), "None")
        self.assertEqual(model.signatures[0].abi_return, "unknown")
        self.assertEqual(model.signatures[1].parent, 1)
        model.refine_call(1, "generator[int]")
        self.assertEqual(model.call_type(1), "generator[int]")
        self.assertEqual(model.types.nodes[model.signatures[1].call_result].kind, "generator")
        self.assertEqual(self.model().signatures, [])

    def test_type_context_interning_and_descriptors(self):
        types = self.rules["TypeContext"]()
        first = types.intern("list[int]")
        self.assertEqual(types.intern("list[int]"), first)
        self.assertEqual(len(types.nodes), 2)
        self.assertEqual(types.ids["list[int]"], first)
        int_id = types.nodes[first].args[0]
        self.assertEqual(types.ids["int"], int_id)
        node = types.resolve("list[int]")
        self.assertIs(node, types.nodes[first])
        self.assertEqual((node.text, node.kind, node.result), ("list[int]", "list", -1))
        self.assertEqual([types.nodes[i].text for i in node.args], ["int"])
        self.assertEqual(node.element_bytes, 8)
        self.assertEqual(types.resolve("int").kind, "int")
        self.assertEqual(types.resolve("i16").element_bytes, 2)
        dict_id = types.intern("dict[str, int]")
        self.assertEqual(types.intern("dict[str, int]"), dict_id)
        self.assertEqual(types.ids["dict[str, int]"], dict_id)
        self.assertEqual([types.nodes[i].text for i in types.resolve("dict[str, int]").args],
                         ["str", "int"])
        self.assertEqual(types.list_element("list[dict[str, int]]"), "dict[str, int]")
        self.assertEqual(types.list_element("dict[str, int]"), "")
        self.assertEqual(types.list_element("list"), "")

    def test_nested_function_multi_params_union_and_containers(self):
        rules = self.rules
        self.assertEqual(rules["type_split_args"]("func(int, str) -> int, list[int | None]"),
                         ["func(int, str) -> int", "list[int | None]"])
        self.assertEqual(rules["ty_func_parts"]("func(func(int) -> int, str) -> int"),
                         ["func(int) -> int", "str", "int"])
        self.assertEqual(rules["ty_func_parts"]("func() -> None"), ["None"])
        self.assertEqual(rules["ty_func_parts"]("int"), [])
        union = "int | list[str | None] | dict[str, int]"
        self.assertEqual(rules["ty_union_split"](union),
                         ["int", "list[str | None]", "dict[str, int]"])
        self.assertEqual(rules["ty_union_domain"]("int | list[str] | dict[str, int]"), 1)
        self.assertEqual(rules["ty_union_domain"]("int | None"), 0)
        self.assertEqual(rules["ty_union_domain"]("unknown"), 1)
        self.assertEqual(rules["ty_union_domain"]("list[int | str]"), 0)
        types = rules["TypeContext"]()
        nested = "func(func(int, str) -> int, list[int | None]) -> dict[str, int]"
        tid = types.intern(nested)
        self.assertEqual(types.intern(nested), tid)
        node = types.resolve(nested)
        self.assertEqual(node.kind, "function")
        self.assertEqual([types.nodes[i].text for i in node.args],
                         ["func(int, str) -> int", "list[int | None]"])
        self.assertEqual(types.nodes[node.result].text, "dict[str, int]")
        self.assertEqual(types.signature(nested),
                         ["func(int, str) -> int", "list[int | None]", "dict[str, int]"])
        self.assertEqual(types.result_type(nested), "dict[str, int]")
        inner = types.resolve("func(int, str) -> int")
        self.assertEqual(inner.kind, "function")
        self.assertEqual([types.nodes[i].text for i in inner.args], ["int", "str"])
        self.assertEqual(types.nodes[inner.result].text, "int")
        list_node = types.resolve("list[int | None]")
        self.assertEqual(list_node.kind, "list")
        self.assertEqual(types.list_element("list[int | None]"), "int | None")
        union_node = types.resolve("int | None")
        self.assertEqual(union_node.kind, "union")
        self.assertEqual([types.nodes[i].text for i in union_node.args], ["int", "None"])
        dict_node = types.resolve("dict[str, int]")
        self.assertEqual(dict_node.kind, "dict")
        self.assertEqual([types.nodes[i].text for i in dict_node.args], ["str", "int"])

    def test_nested_container_queries_and_edge_shapes(self):
        types = self.rules["TypeContext"]()
        nested = "tuple[dict[str, tuple[int, ...]], func(tuple[int, str]) -> list[set[int]], set[bytes]]"
        self.assertEqual(types.tuple_elements(nested),
                         ["dict[str, tuple[int, ...]]",
                          "func(tuple[int, str]) -> list[set[int]]", "set[bytes]"])
        self.assertEqual(types.dict_key("dict[str, tuple[int, ...]]"), "str")
        self.assertEqual(types.dict_value("dict[str, tuple[int, ...]]"), "tuple[int, ...]")
        self.assertEqual(types.list_element("list[set[int]]"), "set[int]")
        self.assertEqual(types.set_element("set[bytes]"), "bytes")
        self.assertEqual(types.tuple_elements("tuple[ ]"), [])
        self.assertEqual(types.list_element("list[ ]"), "")
        self.assertEqual(types.dict_key("dict[ , ]"), "")
        self.assertEqual(types.set_element("set[ ]"), "")
        self.assertEqual(types.tuple_elements("tuple[ int , str ]"), ["int", "str"])
        self.assertEqual(types.tuple_element("tuple[ int , str ]", 1), "str")
        self.assertEqual(types.tuple_elements("list[int]"), [])
        fresh = self.rules["TypeContext"]()
        self.assertEqual(fresh.list_element("int"), "")
        self.assertEqual(fresh.dict_key("str"), "")
        self.assertEqual(fresh.set_element("int"), "")
        self.assertEqual(fresh.tuple_elements("int"), [])
        self.assertEqual(fresh.tuple_element("int", 0), "unknown")
        self.assertFalse(fresh.tuple_unchecked("int", 0))
        self.assertEqual(fresh.tuple_variadic_element("int"), "unknown")
        self.assertEqual(fresh.ids, {})

    def test_function_facts_freeze_copies_inputs(self):
        types = self.rules["TypeContext"]()
        facts = self.rules["FunctionFacts"](types)
        names = ["x", "y"]
        texts = ["int", "list[str]"]
        annotations = ["int", "list[str]"]
        declared_globals = ["g"]
        facts.freeze(names, texts, annotations, declared_globals)
        self.assertIs(facts.types, types)
        self.assertEqual(facts.names, ["x", "y"])
        self.assertEqual(facts.type_ids, [types.intern("int"), types.intern("list[str]")])
        self.assertEqual(facts.annotations, ["int", "list[str]"])
        self.assertEqual(facts.declared_globals, ["g"])
        self.assertEqual(facts.type_of("x"), "int")
        self.assertEqual(facts.type_of("y"), "list[str]")
        self.assertEqual(facts.type_of("missing"), "")
        names[0] = "q"
        names.append("z")
        texts[0] = "str"
        annotations[0] = "str"
        declared_globals.append("h")
        facts.names.append("w")
        self.assertEqual(facts.names, ["x", "y", "w"])
        self.assertEqual(names, ["q", "y", "z"])
        self.assertEqual(facts.type_ids, [types.intern("int"), types.intern("list[str]")])
        self.assertEqual(facts.annotations, ["int", "list[str]"])
        self.assertEqual(facts.declared_globals, ["g"])
        self.assertEqual(facts.type_of("x"), "int")
        self.assertEqual(facts.type_of("z"), "")
        self.assertEqual(facts.type_of("w"), "")
        facts.freeze(["a"], ["bool"], [], [])
        self.assertEqual(facts.names, ["a"])
        self.assertEqual(facts.type_ids, [types.intern("bool")])
        self.assertEqual(facts.annotations, [])
        self.assertEqual(facts.declared_globals, [])
        self.assertEqual(facts.type_of("a"), "bool")
        self.assertEqual(facts.type_of("x"), "")

    def test_function_facts_last_binding_and_empty_types(self):
        types = self.rules["TypeContext"]()
        facts = self.rules["FunctionFacts"](types)
        facts.freeze(["x", "y", "x", "empty", "empty"],
                     ["int", "str", "list[int]", "", ""],
                     ["int", "str", "list[int]", "", "ann"],
                     ["g", "g"])
        self.assertEqual(facts.names, ["x", "y", "x", "empty", "empty"])
        self.assertEqual([types.nodes[i].text for i in facts.type_ids],
                         ["int", "str", "list[int]", "", ""])
        self.assertEqual(facts.type_of("x"), "list[int]")
        self.assertEqual(facts.type_of("y"), "str")
        self.assertEqual(facts.type_of("empty"), "")
        self.assertEqual(facts.type_of("missing"), "")
        self.assertEqual(facts.annotations, ["int", "str", "list[int]", "", "ann"])
        self.assertEqual(facts.declared_globals, ["g", "g"])
        empty = self.rules["FunctionFacts"](types)
        empty.freeze([], [], [], [])
        with self.assertRaisesRegex(ValueError, "name/type count"):
            empty.freeze(["x"], [], [], [])
        self.assertEqual(empty.type_of("x"), "")

    def test_function_info_owns_local_facts(self):
        types = self.rules["TypeContext"]()
        info = self.rules["FunctionInfo"](types, 7, False, ["p"], "int")
        self.assertIsInstance(info.locals, self.rules["FunctionFacts"])
        self.assertIs(info.locals.types, types)
        self.assertEqual(info.locals.names, [])
        self.assertEqual(info.locals.type_of("x"), "")
        info.locals.freeze(["x", "x"], ["int", "str"], ["int", "str"], ["g"])
        self.assertEqual(info.locals.type_of("x"), "str")
        other = self.rules["FunctionInfo"](types, 8, False, [], "None")
        self.assertEqual(other.locals.type_of("x"), "")
        self.assertEqual(other.locals.names, [])

    def test_parameter_evidence_conflicts_and_fill_cleanup(self):
        evidence = self.rules["ParameterEvidence"]()
        evidence.observe(3, 1, 10)
        evidence.observe(3, 1, 10)
        evidence.observe(4, 0, 11)
        self.assertEqual(evidence.positions, [[3, 1, 10], [4, 0, 11]])
        self.assertEqual(evidence.index, {"3:1": 0, "4:0": 1})
        evidence.observe(3, 1, 12)
        self.assertEqual(evidence.positions[0], [3, 1, -1])
        evidence.observe(3, 1, 10)
        self.assertEqual(evidence.positions[0], [3, 1, -1])
        evidence.observe(4, 0, 11)
        self.assertEqual(evidence.positions[1], [4, 0, 11])
        self.assertEqual(len(evidence.positions), 2)
        self.assertEqual(evidence.rejected, set())
        model = self.model()
        self.assertEqual(model.lookup_fill(5, "x"), "")
        model.record_fill(5, "x", "list[int]")
        first_type = model.fills["5:x"]
        self.assertEqual(model.lookup_fill(5, "x"), "list[int]")
        model.record_fill(5, "x", "str")
        self.assertEqual(model.lookup_fill(5, "x"), "list[int]")
        self.assertEqual(model.fills["5:x"], first_type)
        self.assertEqual(model.lookup_fill(5, "y"), "")
        self.assertEqual(model.lookup_fill(6, "x"), "")
        model.applied.extend([1, 2])
        model.clear_fills()
        self.assertEqual(model.fills, {})
        self.assertEqual(model.applied, [])
        self.assertEqual(model.lookup_fill(5, "x"), "")
        self.assertIn("list[int]", model.types.ids)
        self.assertEqual(model.types.ids["list[int]"], first_type)
        model.record_fill(5, "x", "str")
        self.assertEqual(model.lookup_fill(5, "x"), "str")
        self.assertEqual(model.fills["5:x"], model.types.ids["str"])

    def test_driver_group_shards_do_not_cross_class_bodies(self):
        import ast
        import units
        paths = units.manifest.group_paths("pc")
        self.assertGreater(len(paths), 1)
        classes = []
        for path in paths:
            source = Path(path).read_text(encoding="utf-8")
            with self.subTest(shard=Path(path).name):
                tree = ast.parse(source, filename=path)
                self.assertTrue(tree.body)
                classes.extend(node.name for node in tree.body
                               if isinstance(node, ast.ClassDef))
        self.assertIn("Native", classes)


class ReentrantLowerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import units  # Installs the compiler tools directory on sys.path.
        import pc_irfast_check
        cls.ns = pc_irfast_check.load_ns()

    def prepare(self, path, source, win64, level):
        ns = self.ns
        path.write_text(source, encoding="utf-8")
        mod = ns["parse_source"](source)
        ns["desugar_module"](mod, 0)
        build = ns["BuildContext"](ns["OptOptions"]())
        ns["pc_bind_target"](build, "win64" if win64 else "sysv")
        options = build.lower
        options.level = level
        prepared = ns["lower_prepare_module"](mod, str(path), 0, [], ns["ModuleIdentity"](""),
                                              options, ns["EmissionPolicy"](False))
        return (*prepared, mod.kids)

    def finish(self, state):
        self.ns["lower_finish_module"](*state)
        return self.ns["dump_ir"](state[0])

    def test_lower_plans_do_not_reach_emission(self):
        import ast
        edges = {}
        for shard in (build.ROOT / "src/lower").glob("*.py"):
            for fn in ast.parse(shard.read_text(encoding="utf-8")).body:
                if isinstance(fn, ast.FunctionDef):
                    edges[fn.name] = {node.func.id for node in ast.walk(fn)
                                      if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
        emit = {"gen_expr", "gen_stmts", "fn_slot_new", "fn_new_block", "fn_alloc",
                "builder_record", "e_call_rt", "e_call_rt_void", "intern_str"}
        queries = {"analyze_module", "expr_type", "numeric_call_plan", "receiver_list_layout"}
        plans = {"resolve_call_name", "resolve_call_member", "codec_plan", "plan_binding",
                 "constructor_target", "unary_target", "abs_call_plan",
                 "imported_binding_plan", "static_binding_error", "dynamic_conversion_action",
                 "actual_alias_action", "numeric_needs_convert"}
        for name in queries | plans:
            self.assertIn(name, edges)
            seen, todo = set(), [name]
            while todo:
                callee = todo.pop()
                if callee not in seen:
                    seen.add(callee)
                    todo.extend(edges.get(callee, ()))
            self.assertFalse(seen & emit, (name, seen & emit))
            if name in plans:
                self.assertNotIn("expr_type", seen, name)
                # Imported unary lookup checks for cyclic class hierarchies.
                # No other diagnostic may escape the decision layer.
                allowed = {"pymodcls_base_ci"} if name in {"unary_target", "abs_call_plan"} else set()
                diagnostics = {fn for fn in seen if "unsup" in edges.get(fn, ())}
                self.assertFalse(diagnostics - allowed, (name, diagnostics))
        self.assertNotIn("fn_find", edges["gen_call_bound_name"])
        self.assertNotIn("pymod_from_row", edges["pymod_from_ret"])

    def test_receiver_layout_is_not_a_language_fact(self):
        ns = self.ns
        path = build.ROOT / "bench/realistic/obj_dispatch.py"
        source = path.read_text(encoding="utf-8")
        for level in (0, 2):
            with self.subTest(level=level):
                tree = ns["parse_source"](source)
                ns["desugar_module"](tree, 0)
                options = ns["LowerOptions"]()
                options.level = level
                m, env = ns["analyze_module"](tree, str(path), 0, [], ns["ModuleIdentity"](""),
                                              options, ns["EmissionPolicy"](False))
                names = ("shapes", "s")
                slots = [ns["gfind"](m, name) for name in names]
                baseline = ["list[unknown]", "unknown"]
                original = m.globals_t
                self.assertEqual([original[i] for i in slots], baseline)
                if level == 2:
                    view = ns["receiver_emission_env"](m, env, tree.kids)
                    self.assertEqual([view.get(k) for k in names], ["list[Shape]", "Shape"])
                    self.assertEqual([m.globals_t[i] for i in slots], ["list[Shape]", "Shape"])
                    self.assertEqual([original[i] for i in slots], baseline)
                self.assertEqual([env.get(k) for k in names], baseline)
        with tempfile.TemporaryDirectory() as td:
            # An observable alias invalidates the closed-family proof.
            state = self.prepare(Path(td) / "escape.py", source + "\ncopy = shapes\n", 0, 2)
            self.assertEqual(state[1].get("shapes"), "list[unknown]")

    def test_constructor_and_unary_targets(self):
        from unittest.mock import patch
        ns = self.ns
        source = "class Box:\n    def __abs__(self) -> int:\n        return 7\n"
        with tempfile.TemporaryDirectory() as td:
            m, env, f, _ = self.prepare(Path(td) / "targets.py", source, 0, 0)
            resolve = ns["constructor_target"]
            direct = resolve(m.imports, "Box", "")
            alias = resolve(m.imports, "factory", "type[Box]")
            self.assertEqual((direct.kind, direct.result), ("class", "Box"))
            self.assertEqual(alias.index, direct.index)
            self.assertEqual(resolve(m.imports, "factory", "type[ValueError]").kind, "exception")
            self.assertEqual(resolve(m.imports, "factory", "int").kind, "")
            env.set("x", "Box")
            call = ns["parse_source"]("abs(x)\n").kids[0].kids[0]
            plan = ns["numeric_call_plan"](m, env, call, "abs")
            self.assertEqual((plan.action, plan.result), ("method", "int"))
            hits = []
            def lookup(*args):
                self.fail("emitter repeated unary resolution")
            with patch.dict(ns, unary_target=lookup, gen_expr=lambda *args: 42,
                            e_vcall=lambda m, f, slot, ret, args: hits.append((slot, ret, args)) or 7,
                            rc_method_result=lambda *args: None):
                self.assertEqual(ns["emit_abs_plan"](m, f, env, plan, "abs"), 7)
            self.assertEqual(hits, [(plan.unary.slot, "int", [42])])

    def test_numeric_plan_separates_result_and_execution(self):
        ns = self.ns
        with tempfile.TemporaryDirectory() as td:
            m, env, _, _ = self.prepare(Path(td) / "numbers.py", "pass\n", 0, 0)
            for text, action, result in (("pow(2, 3)", "scalar", "int"),
                                         ("pow(2.0, 3)", "scalar", "float"),
                                         ("pow(2, 7, 5)", "widen_after_eval", "int"),
                                         ("round(3.5)", "float", "int"),
                                         ("round(3.5, 0)", "float", "float"),
                                         ("round(4, -1)", "signed", "int")):
                call = ns["parse_source"](text + "\n").kids[0].kids[0]
                plan = ns["numeric_call_plan"](m, env, call, text.partition("(")[0])
                self.assertEqual((plan.action, plan.result), (action, result), text)
                self.assertEqual(ns["expr_type"](m, env, call), plan.result, text)

    def test_codec_decisions_preserve_order_and_errors(self):
        from unittest.mock import patch
        ns = self.ns
        def shape(source, kind):
            node = ns["parse_source"](source + "\n").kids[0].kids[0]
            return ns["codec_plan"](node, kind)
        plan = shape('"abc".encode(errors=err(), encoding=enc())', 1)
        self.assertEqual((plan.result, plan.slots, plan.error), ("bytes", [1, 0], ""))
        calls = []
        def record(m, f, env, arg):
            calls.append(ns["grp"](arg, "func:")[0].head)
            return len(calls)
        with patch.dict(ns, gen_expr=record, expr_type=lambda *args: "str"):
            values = ns["emit_codec_args"](None, None, None, plan)
        self.assertEqual(calls, ["Name(err)", "Name(enc)"])
        self.assertEqual(values.regs, [2, 1, -1])
        self.assertEqual(plan.slots, [1, 0])
        self.assertEqual(shape('bytes(errors=e(), source=s(), encoding=c())', 2).slots, [2, 0, 1])
        self.assertEqual(shape('b"a".decode("ascii", encoding=enc())', 0).error,
                         "argument for decode() given by name ('encoding') and position (1)")
        self.assertEqual(shape('b"a".decode("ascii", encoding=x(), errors=y())', 0).error,
                         "decode() takes at most 2 arguments (3 given)")
        self.assertEqual(shape('b"a".decode(*args)', 0).reject, "decode starred argument")

    def test_lower_phase_order_and_plan_isolation(self):
        from unittest.mock import patch
        ns = self.ns
        source = "def inner(x: str) -> bytes:\n    return x.encode(errors='strict')\nprint(inner('a'))\n"
        required = ["fixup_early_releases", "devirt_irmod", "lower_owned_facts", "lower_frame_facts"]
        with tempfile.TemporaryDirectory() as td:
            for level in (0, 2):
                state = self.prepare(Path(td) / "phase.py", source, 0, level)
                m = state[0]
                body = m.body_plans[1]
                events = []
                def traced(name, fn):
                    def execute(*args):
                        events.append(name)
                        return fn(*args)
                    return execute
                stages = ["lower_capture_facts", "lower_specialize_module", *required]
                with patch.dict(ns, {name: traced(name, ns[name]) for name in stages}):
                    self.finish(state)
                self.assertEqual(events, stages if level else [stages[0], *required])
                self.assertIsNot(m.funcs[1].pnames, body.pnames)
                self.assertEqual(body.pnames, ["x"])

    def test_wrapper_failure_restores_caller(self):
        from unittest.mock import patch
        ns = self.ns
        with tempfile.TemporaryDirectory() as td:
            m, _, f, _ = self.prepare(Path(td) / "caller.py", "pass\n", 0, 0)
            m.expect, m.expr_line = "bytes", 42
            m.cb_names.append("self")
            scopes, names = m.imports.scopes, m.cb_names
            def fail(*args):
                self.assertEqual((m.cb_names, m.expect, m.expr_line), ([], "", 0))
                raise ValueError("wrapper failure")
            with patch.dict(ns, emit_bbm_body=fail), self.assertRaisesRegex(ValueError, "wrapper failure"):
                ns["emit_bbm_wrapper"](m, f, ns["WrapperRequest"]("str", "upper", [], "str", 7))
            self.assertIs(m.imports.scopes, scopes)
            self.assertIs(m.cb_names, names)
            self.assertEqual((m.expect, m.expr_line), ("bytes", 42))

    def test_numeric_lexer_contracts(self):
        import units
        display = {key: self.ns[key] for key in ("cast_i64", "cast_u64")}
        source, _, _ = units.splice.module_source(units.splice.MODULES["lexer"], "drop")
        exec(compile(source, "display", "exec"), display)
        for literal, kind, text, detail in (
            ("0x_FF", "INT", "FF", "INT           value=255"),
            ("0B_10", "INT", "10", "INT           value=2"),
            ("0o_17", "INT", "17", "INT           value=15"),
            ("0_0", "INT", "0_0", "INT           value=0"),
            ("9_223_372_036_854_775_808", "INTU64", str(2**63), "INT           value=-9223372036854775808"),
            ("0xffff_ffff_ffff_ffff", "INTU64", str(2**64-1), "INT           value=-1"),
            ("0x10000000000000000", "INTBIG", str(2**64), "INT           value=0"),
            (".5e+0_1", "FLOAT", ".5e+0_1", "FLOAT         value=5"),
            ("01_2J", "COMPLEX", "01_2J", "COMPLEX"),
        ):
            with self.subTest(literal=literal):
                prod = self.ns["Lexer"](literal + "+")
                view = display["Lexer"](literal + "+")
                prod.scan_number()
                view.scan_number()
                tok, = prod.toks
                self.assertEqual((tok.kind, tok.text), (kind, text))
                self.assertEqual(view.out[0].strip(), "1:1   " + detail)
                self.assertEqual((prod.pos, view.pos_bytes), (len(literal), len(literal)))
        for literal, end, error in (("0x__A", 5, "invalid underscore"), ("0b102", 4, "invalid digit"),
                                    ("012", 3, "leading zeros"), ("1e+_2", 3, "invalid exponent"),
                                    ("1_.0", 4, "invalid underscore"), ("0x_", 3, "invalid number")):
            for lexer in (self.ns["Lexer"], display["Lexer"]):
                lx = lexer(literal)
                with self.assertRaisesRegex(ValueError, error):
                    lx.scan_number()
                self.assertEqual(lx.pos, end, literal)

    def test_desugar_field_roles(self):
        ns = self.ns
        tree = ns["parse_source"]("x = (alias := map)\ndef inner(slice):\n    range = 1\n")
        binds = {}
        ns["collect_stmts_binds"](tree.kids, binds)
        self.assertEqual(set(binds), {"x", "alias", "inner"})
        for dc in (0, 1):
            tree = ns["parse_source"](
                "class C(metaclass=(lambda: object)()):\n    pass\n"
                "try:\n    pass\nexcept (lambda: ValueError)() as err:\n    pass\n"
                "else:\n    assert True, (lambda: 1)()\n")
            ns["desugar_module"](tree, dc)
            cls, stmt = [x for x in tree.kids if x.kind in ("CLASSDEF", "TRY")]
            decl, assertion = stmt.elsebody
            self.assertEqual(decl.lambda_mode, 1)
            for call in (cls.kw_defaults[0], stmt.exc_types[0], ns["first_kid"](assertion, "msg:")):
                self.assertEqual(ns["first_kid"](call, "func:").lambda_mode, 2)

    def test_fstring_expression_lines(self):
        tree = self.ns["parse_source"]("a = 1\nb = 2\nprint(f\"id={a+1}\")\n")
        found = []

        def walk(node):
            if node.line:
                found.append((node.kind, node.head, node.line))
            for kid in node.kids:
                walk(kid)
            for group in node.groups:
                for kid in group.kids:
                    walk(kid)
            for kid in node.elsebody:
                walk(kid)

        for stmt in tree.kids:
            walk(stmt)
        self.assertIn(("FMT", "FormattedValue(conv=-1)", 3), found)
        self.assertIn(("BIN", "BinOp(+)", 3), found)
        self.assertEqual([line for kind, head, line in found if head == "Name(a)"], [1, 3])

    def test_runtime_interfaces_are_self_contained(self):
        import runtime_signatures as probe

        runtime = build.ROOT / "runtime"
        headers = sorted(runtime.glob("rt_api_*.h"))
        self.assertTrue(headers)
        for header in headers:
            for mode in ("", "#define PA_RC_NO_INLINE 1\n"):
                with self.subTest(header=header.name, mode=mode):
                    probe._cc(runtime, "-fsyntax-only", "-x", "c", "-",
                              source=f'{mode}#include "{header.name}"\n')

    def test_runtime_contract_against_c(self):
        import runtime_signatures as probe
        from unittest.mock import patch
        ns = self.ns
        catalog = ns["RUNTIME_ABI"]
        plain = {name: row.split()[0] for row in ns["RT_PROTOTYPES"] for name in row.split()[1:]}
        self.assertEqual(set(catalog.generic), plain.keys() | {entry.name for entry in ns["RT_GENERIC"]})
        self.assertEqual(set(catalog.index), catalog.generic.keys() | {e.name for e in ns["RT_SPECIAL"]})
        by_signature = {}
        for symbol, sig in plain.items():
            entry = ns["runtime_entry"](symbol)
            self.assertEqual((entry.signature, entry.arity), (sig, len(sig) - 1))
            self.assertIs(by_signature.setdefault(sig, entry), entry)
            self.assertTrue(entry.may_raise and entry.allocates and not entry.noreturn)
            self.assertEqual(entry.effect(0), "?")
        with self.assertRaisesRegex(ValueError, "duplicate runtime symbol"):
            ns["RuntimeCatalog"](["ii pa_a", "ip pa_a"], [], [])
        rows = {}
        for name, entry in catalog.index.items():
            self.assertTrue(entry.signature, name)
            self.assertIn(len(entry.inputs), (0, entry.arity), name)
            self.assertFalse(set(entry.inputs) - set("rwct?"), name)
            if entry.protocol == "tagged":
                self.assertEqual(catalog.index[name + "_t"].signature[0], "d")
            if entry.protocol == "bufh":
                # Compiler-internal hoisted fast-path pseudo-ops lowered inline;
                # cold fallback calls the base runtime symbol instead.
                self.assertTrue(name.endswith("_h") and name[:-2] in catalog.index, name)
                continue
            if entry.protocol == "bufu":
                # Compiler-internal BCE-proven unchecked pseudo-ops lowered inline;
                # no runtime symbol or cold fallback is emitted.
                self.assertTrue(name.endswith("_u") and name[:-2] in catalog.index, name)
                continue
            rows[name] = entry.signature[0], entry.signature[1:]
        probe.check_layout(build.ROOT, ns)
        actual = probe.extract_signatures(build.ROOT)
        with patch.object(probe, "extract_signatures", return_value=actual):
            probe.check_signatures(build.ROOT, rows)
            for wrong in [("i", "pppi"), ("p", "pppii"), ("i", "pppif")]:
                with self.assertRaisesRegex(ValueError, "pa_re_subn_str"):
                    probe.check_signatures(build.ROOT, {"pa_re_subn_str": wrong})
        for key in ("RT_ABI_VERSION", "RT_FRAME_SCAN_ONLY", "RT_FRAME_CFA",
                    "RT_LIST_DATA_OFFSET", "RT_DYNAMIC_BYTES", "RT_RC_RC_OFFSET"):
            with self.assertRaisesRegex(ValueError, key):
                probe.check_layout(build.ROOT, {**ns, key: ns[key] + 1})

    def test_runtime_control_and_effects(self):
        ns = self.ns
        parse = ns["ir_parse_inst"]
        for name, terminal, raises in [("pa_raise_args", True, True), ("pa_raise_own", True, True),
                                      ("pa_sys_exit", True, False), ("pa_rc_mark", False, False),
                                      ("pa_exc_reraise_value_if", False, True), ("pa_unknown", False, True)]:
            entry = ns["runtime_entry"](name)
            args = ", ".join("%" + str(i) for i in range(entry.arity))
            call = parse(f"_ = call.rt {name}({args})")
            for check in ("verify_terminator", "bce_terminator", "unr_terminator"):
                self.assertEqual(bool(ns[check](call)), terminal, (name, check))
            self.assertEqual(ns["is_noreturn_rtname"](name), terminal)
            self.assertEqual(ns["verify_may_raise"](call), raises)
            block = ns["IRBlock"](0, "entry", [call])
            func = ns["IRFunc"](0, "effects", "None", [], [], [block])
            mask = ns["irc_function_effects"](func, 1)
            self.assertEqual(bool(mask & ns["IR_EFFECT_ALLOCATE"]), entry.allocates)
            self.assertEqual(bool(mask & ns["IR_EFFECT_EXCEPTION"]), raises)
        use = ns["ir_reference_use"]
        append = parse("_ = call.rt pa_list_append(%0, %1, %2)")
        self.assertTrue(use(append, 0) & ns["REF_WRITE"])
        self.assertTrue(use(append, 1) & ns["REF_CAPTURE"])
        self.assertEqual(use(parse("_ = call.rt pa_rc_temp_take(%0)"), 0), ns["REF_CONSUME"])
        self.assertEqual(use(parse("_ = call.rt pa_unknown(%0)"), 0), ns["REF_ALL"])
        ns["runtime_check_call"]("pa_dict_try_get", 2)  # C adds a third, implicit slot address.
        for name, count in [("pa_dict_try_get", 3), ("pa_queue_new", 1), ("pa_re_subn_str", 4), ("pa_any_neg_t", 3)]:
            with self.assertRaisesRegex(ValueError, name):
                ns["runtime_check_call"](name, count)

    def test_runtime_machine_locations(self):
        ns = self.ns
        _, f = self.machine_fixture("x86_64-win64")
        verify = ns["machine_verify_runtime"]
        sqrt = ns["MachineInst"](ns["parse_inst"]("%1 = call.rt pa_math_sqrt(%0)", "float", 0))
        with self.assertRaisesRegex(ValueError, "expected double"):
            verify(f, sqrt, 32)
        f.vtypes[0] = "unknown"
        with self.assertRaisesRegex(ValueError, "expected double"):
            verify(f, sqrt, 32)
        f.vtypes[0] = "float | None"
        with self.assertRaisesRegex(ValueError, "expected double"):
            verify(f, sqrt, 32)
        # Only the seed layout passes an optional float as an unboxed double.
        f.types.boxed_optionals = False
        verify(f, sqrt, 32)
        f.types.boxed_optionals = True
        f.vtypes[0] = "float"
        verify(f, sqrt, 32)
        sqrt.source.rt = "pa_math_fabs"
        with self.assertRaisesRegex(ValueError, "stale runtime target"):
            verify(f, sqrt, 32)
        pair = ns["MachineInst"](ns["parse_inst"]("%1 = call.rt pa_dyn_from_optional(%0)", "unknown", 0))
        with self.assertRaisesRegex(ValueError, "pair return area"):
            verify(f, pair, 64)
        verify(f, pair, ns["WIN_PAIR_OFFSET"] + ns["RT_DYNAMIC_BYTES"])

    def test_runtime_gc_root_contract(self):
        ns = self.ns
        for target in ("x86_64-sysv", "x86_64-win64"):
            m, f = self.machine_fixture(target)
            f.n_named = 2
            f.slot_reg = ["", ""]
            f.owned, f.owned_unknown, f.scan = [0], [1], [1]
            f.rec_entries = 2
            f.rec_words = ns["RT_FRAME_SLOTS"] + 2
            f.scan_words = f.n_vreg_slots
            f.vtypes[0] = "unknown"
            f.scan_mask = [1 << f.vreg_slot[0]]
            ns["layout_stack_frame"](f)
            frame = f.machine.frame[0]
            frame.verify(f)
            f.scan_mask = [0]
            with self.assertRaisesRegex(ValueError, "missing temporary root"):
                frame.verify(f)
            f.scan_mask = [1 << f.scan_words]
            with self.assertRaisesRegex(ValueError, "outside spill area"):
                frame.verify(f)
            f.scan_mask = []  # NULL means conservatively scan the entire range.
            frame.verify(f)
            f.scan[0] = 0
            with self.assertRaisesRegex(ValueError, "duplicate"):
                frame.verify(f)
            f.scan[0] = 1
            f.slot_reg[1] = "%rbx"
            with self.assertRaisesRegex(ValueError, "register-only"):
                frame.verify(f)

    def test_machine_abi_argument_banks(self):
        ns = self.ns
        types = ["int", "float"] * 9
        for target in ("x86_64-sysv", "x86_64-win64"):
            abi = ns["TargetABI"](target)
            call = ns["MachineCall"](abi, types)
            call.verify(abi, types)
            self.assertEqual(call.legacy(), ns["classify_args_abi"](abi, types))
            registers = [a.phys for a in call.args[:4]]
            if abi.win64:
                self.assertEqual(registers, ["%rcx", "%xmm1", "%r8", "%xmm3"])
                self.assertEqual(call.args[4].offset, 32)
                self.assertEqual(call.args[4].incoming_offset, 40)
                self.assertEqual(call.stack_area, 144)
            else:
                self.assertEqual(registers, ["%rdi", "%xmm0", "%rsi", "%xmm1"])
                self.assertEqual(call.args[12].offset, 0)
                self.assertEqual(call.args[13].phys, "%xmm6")
                self.assertEqual(call.args[15].phys, "%xmm7")
                self.assertEqual(call.stack_area, 32)
            call.args[-1].offset += 8
            with self.assertRaisesRegex(ValueError, "stack argument"):
                call.verify(abi, types)
            call.args[-1].offset -= 8
            call.args[0].phys = "%rsp"
            with self.assertRaisesRegex(ValueError, "integer argument"):
                call.verify(abi, types)

    def machine_fixture(self, target="x86_64-sysv"):
        ns = self.ns
        plan = ns["OutputPlan"]()
        ns["bind_output_plan_target"](plan, target)
        code = [("%0 = const.int 2147483648", "int"), ("%1 = const.int 9", "int"),
                ("%2 = bin.add %0, %1", "int"), ("jump bb1", "")]
        rows = [ns["parse_inst"](s, ty, 0) for s, ty in code]
        tail = ns["parse_inst"]("return %2", "", 0)
        blocks = [ns["Block"](0, "entry", rows), ns["Block"](1, "exit", [tail])]
        f = ns["Func"](0, "fixture", "int", [], [], blocks, plan)
        m = ns["Module"]([], [], [], [f], plan)
        ns["analyze_func"](m, f)
        return m, f

    def test_machine_selection_follows_private_string_rewrite(self):
        ns = self.ns
        plan = ns["OutputPlan"]()
        plan.opt2 = 1
        code = [("%0 = list.new{}", "list[str]"), ("store.slot s0, %0", ""),
                ("%1 = load.slot s0", "list[str]"), ("%2 = const.int 0", "int"),
                ("%3 = load.slot s1", "str"), ("index.set %1[%2] = %3", ""),
                ("return none", "")]
        rows = [ns["parse_inst"](s, ty, 0) for s, ty in code]
        block = ns["Block"](0, "entry", rows)
        f = ns["Func"](0, "set_item", "None", [ns["Param"](1, "str")], ["list[str]", "str"], [block], plan)
        m = ns["Module"]([], [], [], [f], plan)
        ns["analyze_func"](m, f)
        selected = f.machine.blocks[0][5]
        self.assertEqual((selected.opcode, selected.source.rt), ("call.rt", "pa_strvec_set"))
        self.assertEqual(selected.reads, [1, 2, 3])
        ns["machine_verify"](m, f)

    def test_machine_allocation_and_verifier(self):
        ns = self.ns
        for target in ("x86_64-sysv", "x86_64-win64"):
            m, f = self.machine_fixture(target)
            ns["machine_verify"](m, f)
            self.assertEqual(f.machine.succ, [[1], []])
            self.assertEqual([i.mnemonic for i in f.machine.blocks[0]], ["movabsq", "movq", "addq", ""])
            self.assertEqual((f.bytes + 8) % 16, 0)
            self.assertGreaterEqual(f.machine.frame[0].outgoing, m.plan.abi.shadow_space)
            f.machine.vregs[0].offset += 8
            with self.assertRaisesRegex(ValueError, "spill object"):
                ns["machine_verify"](m, f)
            f.machine.vregs[0].offset -= 8
            f.vreg_slot[1] = f.vreg_slot[0]
            with self.assertRaisesRegex(ValueError, "overlapping spill"):
                ns["machine_verify"](m, f)

    def test_machine_rejects_invalid_output_before_label(self):
        ns = self.ns
        for what in ("frame", "opcode", "uses", "successor", "width"):
            m, f = self.machine_fixture()
            rows = f.machine.blocks[0]
            if what == "frame": f.pad += 8
            if what == "opcode": rows[2].source.op = "bin.mul"
            if what == "uses": rows[2].reads[1] = 0
            if what == "successor": f.machine.succ[0] = [0]
            if what == "width": rows[0].mnemonic = "movq"
            state = ns["new_state_for_plan"](f.nv, m.plan)
            with self.assertRaises(ValueError, msg=what):
                ns["emit_func"](state, m, f)
            self.assertEqual(state.out, [])
        m, f = self.machine_fixture()
        f.blocks[0].insts[-1].tgt = 9
        with self.assertRaisesRegex(ValueError, "branch target"):
            ns["machine_select"](f)

    def test_rc_proofs_reject_stale_and_aliased_values(self):
        ns = self.ns
        parse = ns["ir_parse_inst"]
        for middle in ("%0 = const.int 0  ; int", "_ = call.rt unknown()", "_ = call.rt pa_rc_cleanup(%1)"):
            rows = [parse(s) for s in ("_ = call.rt pa_rc_temp(%0)", middle, "_ = call.rt pa_rc_temp_take(%0)")]
            self.assertFalse(ns["rc_transfer_plan"](rows))
        rows = [parse(s) for s in ("_ = call.rt pa_rc_temp(%0)", "%1 = mov %0", "_ = call.rt pa_rc_temp_take(%0)")]
        self.assertEqual(ns["rc_transfer_plan"](rows), {0, 2})
        self.assertEqual(len(rows), 3)
        for addressed in (False, True):
            m = ns["IRModule"]()
            code = (["%0 = slot.addr s0  ; ptr"] if addressed else []) + [
                "%1 = const.int 0  ; int", "store.slot s0, %1", "%2 = load.slot s0  ; list[int]",
                "_ = call.rt pa_rc_dec(%2)", "return none"]
            block = ns["IRBlock"](0, "entry", list(map(parse, code)))
            m.funcs.append(ns["IRFunc"](0, "rc", "None", [], ["list[int]"], [block]))
            ns["ir_run_pass"](m, "rc_immortal_elide")
            self.assertEqual(any(i.op == "call.rt" for i in block.insts), addressed)

    def test_analysis_reuse_and_forced_rebuild_agree(self):
        import os
        from unittest.mock import patch
        ns = self.ns
        source = ("def total(xs: list[int]) -> int:\n    value = 0\n    i = 0\n"
                  "    while i < len(xs):\n        value += xs[i]\n        i += 1\n"
                  "    return value\nprint(total([1, 2, 3]))\n")
        def run(path, force):
            with patch.dict(os.environ, PYADAMAS_VERIFY_IR="1", PYADAMAS_TRACE_ANALYSES="1",
                            PYADAMAS_RECOMPUTE_ANALYSES=str(force)):
                state = self.prepare(path, source, 0, 2)
                ns["lower_finish_module"](*state)
                ir = ns["irf_opt_input"](state[0])
                ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
                ns["opt_run_module"](ir, "pipe", False, True)
                self.assertFalse(ir.active_analyses)
                return (ns["ir_emit_text"](ir), ir.stats.pipe_log, ir.stats.analysis_log)
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "loop.py"
            cached, forced = run(path, 0), run(path, 1)
        self.assertEqual(cached[:2], forced[:2])
        self.assertEqual(len(cached[2]), len(cached[1]))
        self.assertTrue(any(not row.endswith("hits=0") for row in cached[2]))
        self.assertTrue(all(row.endswith("hits=0") for row in forced[2]))

    def test_pass_preservation_contract(self):
        from unittest.mock import patch
        ns = self.ns
        ir = ns["IRModule"]()
        block = ns["IRBlock"](0, "entry", [ns["ir_parse_inst"]("return none")])
        fn = ns["IRFunc"](0, "solo", "None", [], [], [block])
        ir.funcs.append(fn)
        manager = ns["PassManager"](ir)
        manager.analyses.meter.force = False
        facts = manager.analyses.function(fn)
        graph, definitions = facts.normal(), facts.use_def()
        manager.run("bce")  # no candidate, all facts remain valid
        self.assertIs(facts.use_def(), definitions)
        with patch.dict(ns, dispatch_ir_pass=lambda module, name: [0, 0, 0, 1]):
            manager.run("rc_unknown_specialize")
            self.assertIs(manager.analyses.function(fn).normal(), graph)
            self.assertIsNot(facts.use_def(), definitions)
            manager.run("thread_jump_blocks")
            self.assertIsNot(manager.analyses.function(fn).normal(), graph)
        self.assertEqual(ir.active_analyses, [])

    def test_failed_pass_drops_analysis_context(self):
        from unittest.mock import patch
        ns = self.ns
        ir = ns["IRModule"]()
        manager = ns["PassManager"](ir)
        def broken(module, name):
            module.active_analyses[0].shapes.append(1)
            raise ValueError("pass failed")
        with patch.dict(ns, dispatch_ir_pass=broken):
            with self.assertRaisesRegex(ValueError, "pass failed"):
                manager.run("fold")
        self.assertFalse(ir.active_analyses)
        self.assertFalse(manager.analyses.shapes)
        manager.run("fold")

    def test_memory_handoff_does_not_parse_instruction_lines(self):
        import pc_irfast_check as check
        from unittest.mock import patch
        ns = self.ns
        def forbidden(*args):
            self.fail("in-memory handoff called an instruction parser")
        with tempfile.TemporaryDirectory() as temp:
            program = ("def pick(x: int) -> int:\n    if x > 0:\n        return x + 2\n"
                       "    return 0\nvalues = [pick(3), 4]\nprint(values[0])\n")
            state = self.prepare(Path(temp) / "projection.py", program, 0, 2)
            text = self.finish(state)
            reference = check.module_key(ns["irf_load_module"](text))
            with patch.dict(ns, {key: forbidden for key in (
                    "ir_parse_inst", "irf_inst", "irf_load_module", "ir_parse_text")}):
                self.assertEqual(reference, check.module_key(ns["irf_from_lower"](state[0])))
                ir = ns["irf_opt_input"](state[0])
                ns["verify_pass_ir"](ir, "direct")
                self.assertEqual(reference, check.module_key(ns["irf_opt_output"](ir)))
                ns["ir_apply_opt_meta"](ir, state[0].facts, state[0].str_bytes)
                ns["opt_run_module"](ir, "pipe", False, False)
                optimized = check.module_key(ns["irf_opt_output"](ir))
            self.assertEqual(optimized, check.module_key(ns["irf_load_module"](ns["ir_emit_text"](ir))))

    def test_production_pipeline_without_operand_decoding(self):
        import os
        from unittest.mock import patch
        ns = self.ns
        def forbidden(*args):
            self.fail("production pipeline decoded its own IR spelling")
        source = ("def add(x: int) -> int:\n    return x + 3\n"
                  "def series(n: int):\n    for i in range(n):\n        yield add(i)\n"
                  "def total(xs: list[int]) -> int:\n    n = 0\n"
                  "    for x in xs:\n        n += add(x)\n    return n\n"
                  "print(total([1, 2, 3]))\n")
        # Explicit verification is an independent reader of canonical spelling.
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, PYADAMAS_VERIFY_IR="0"):
            with patch.dict(ns, {key: forbidden for key in (
                    "ir_parse_inst", "ir_parse_text", "irf_inst", "irf_load_module",
                    "operand_registers", "decode_operands", "ir_inst_set", "ir_inst_refresh")}):
                state = self.prepare(Path(temp) / "structured.py", source, 0, 2)
                ns["lower_finish_module"](*state)
                module = state[0]
                ir = ns["irf_opt_input"](module)
                ns["ir_apply_opt_meta"](ir, module.facts, module.str_bytes)
                ns["opt_run_module"](ir, "pipe", False, False)
                backend = ns["irf_opt_output"](ir)
                self.assertGreater(len(backend.funcs), 2)
            ns["verify_pass_ir"](ir, "after structured pipeline")

    def test_worker_packets_publish_all_or_nothing(self):
        ns = self.ns
        m = ns["IrMod"]("workers.py", ns["ModuleIdentity"](""))
        m.fn_scan_count = 4
        m.fn_expected = [2, 3]
        publish = ns["lower_publish_bodies"]
        lanes = [[1], [2]]
        first, second = "2\x02a\x01", "3\x02b\x01"
        for payloads in ([], [first], [first, first], [first, "4\x02x\x01"],
                         [first, "x\x02b\x01"], [first, second[:-1]], [first, "3\x02\x01"],
                         [first + second, "1\x02method\x01"], [second, first], [first, "0\x02b\x01"]):
            with self.subTest(payloads=payloads):
                self.assertFalse(publish(m, lanes, payloads))
                self.assertEqual(m.transport.packets, [])
        self.assertTrue(publish(m, lanes, [first + "1\x02method\x01", second]))
        self.assertEqual(m.transport.packets, ["", "method", "a", "b"])

    def test_binding_plan_is_ordered_and_non_emitting(self):
        ns = self.ns
        call = ns["parse_source"]("f(1, b=side(), **extra, a=last())\n").kids[0].kids[0]
        plan = ns["imported_binding_plan"](call, ["int", "*", "str"], ["a", "", "b"])
        self.assertEqual((len(plan.positional), plan.npos), (1, 1))
        self.assertEqual([(s.name, s.slot, s.mapping) for s in plan.keywords],
                         [("b", 2, False), ("**", -1, True), ("a", 0, False)])
        self.assertEqual(ns["dynamic_conversion_action"]("unknown", "int | None", True), "optional_int")
        with tempfile.TemporaryDirectory() as td:
            m, env, _, _ = self.prepare(Path(td) / "f.py", "def f() -> int:\n    return 1\n", 0, 0)
            decl = m.semantic.functions
            before = (dict(decl.first), dict(decl.counts), decl.cursor)
            self.assertEqual(ns["resolve_call_name"](m.semantic, env, "f"), 1)
            self.assertEqual(ns["resolve_call_name"](m.semantic, env, "unbound"), -1)
            self.assertEqual(before, (decl.first, decl.counts, decl.cursor))

    def test_packet_projection_without_text_decoders(self):
        import pc_irfast_check as check
        from unittest.mock import patch
        ns = self.ns
        ir = ns["ir_parse_text"](check.SYNTH_IR)
        fn = ns["IrFn"](0, "wire", "int")
        fn.literal_ids = [7, 8]
        fn.big_ids = [9]
        fields, expected = [], []
        for block in ir.funcs[0].blocks:
            fields.extend([block.name, str(len(block.insts))])
            for ins in block.insts:
                before = ns["ir_inst_render"](ins)
                rec = ns["Rec"]()
                for key in ("op", "dst", "dash", "typ", "line", "uses", "operands"):
                    setattr(rec, key, getattr(ins, key))
                ns["lower_pack_record"](fields, rec)
                projected = before.replace("const.str #0", "const.str #7").replace("const.big #0", "const.big #9")
                expected.append(check.inst_key(ns["irf_inst"](projected, ins.typ, ins.line)))
        fn.wire = chr(3).join(fields)
        self.assertNotIn(" = ", fn.wire)
        self.assertNotIn("%", fn.wire)
        def forbidden(*args):
            self.fail("packet materialization parsed IR spelling")
        with patch.dict(ns, {key: forbidden for key in (
                "ir_parse_inst", "irf_inst", "decode_operands", "operand_registers")}):
            from types import SimpleNamespace
            container = SimpleNamespace(funcs=[fn])
            delayed = ns["irf_materialize"](container, 0)
            self.assertTrue(fn.wire)
            ns["lower_load_blocks"](fn)
            eager = ns["irf_materialize"](container, 0)
            self.assertEqual(fn.wire, "")
            for blocks in (delayed, eager):
                self.assertEqual(expected, [check.inst_key(i) for b in blocks for i in b.insts])
        fn.wire = chr(3).join(fields[:-1])
        with self.assertRaisesRegex(ValueError, "invalid parallel block size"):
            ns["lower_packet_blocks"](fn)

    def test_structured_rebuild_preserves_metadata(self):
        from unittest.mock import patch
        ns = self.ns
        ins = ns["ir_parse_inst"]("%6 = index.get.unchecked %2[%3]")
        ins.origin, ins.rw_slot, ins.guarded_index = 8, 4, 9
        ins.uses = [11, 12]
        with patch.dict(ns, {"decode_operands": None, "operand_registers": None}):
            ns["ir_inst_rebuild"](ins)
        self.assertEqual(ns["ir_inst_render"](ins), "%6 = index.get.unchecked %11[%12]")
        self.assertEqual((ins.origin, ins.rw_slot, ins.guarded_index), (8, 4, 9))

    def test_special_operand_projection(self):
        from pc_irfast_check import inst_key
        for text in ("%1 = vcall %0[2](%0, %0)", "%1 = super[3] %0[4](%0, %2)",
                     "%1 = vcall.static %0[4](%2)", "%1 = call %0(%0)",
                     "%1 = gen.new g3", "gen.set %1, s4, %2", "gen.await %0, state=9",
                     "field.set4f %3+16 = %5", "%1 = ptr.load %2[%3]",
                     "%1 = const.float -0.5", "%2 = struct.copy %0, 16",
                     "%3 = load.extern v5", "store.extern v2, %1", "import.module m4"):
            with self.subTest(text=text):
                ins = self.ns["ir_parse_inst"](text)
                actual = self.ns["irf_project"](text, ins.op, ins.dst, ins.uses, ins.operands, "", 7)
                self.assertEqual(inst_key(actual), inst_key(self.ns["irf_inst"](text, "", 7)))

    def test_declared_union_proofs(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "proof.py"
            for level in (0, 2):
                for win in (0, 1):
                    for body in ("return x", "y: int = x\n    return y"):
                        src = f"def f(x: int | str) -> int:\n    {body}\nprint(f(3))\n"
                        with self.assertRaisesRegex(ValueError, "unmatched union member str"):
                            self.finish(self.prepare(path, src, win, level))
                    self.finish(self.prepare(path, "def f(x: int | str) -> int:\n    if isinstance(x, int):\n        return x\n    return 0\nprint(f(3))\n", win, level))
                    with self.assertRaisesRegex(ValueError, "B -> A"):
                        self.finish(self.prepare(path, "class A:\n    pass\nclass B:\n    pass\ndef f(x:A)->int:\n    return 1\nprint(f(B()))\n", win, level))

    def test_package_flags_are_not_sticky(self):
        ns = self.ns
        filter_args = ns["pkg_cli_filter"]
        self.assertEqual(filter_args(["pa", "check", "--offline", "--locked", "x.py"]), ["pa", "check", "x.py"])
        self.assertEqual((ns["PKG_CLI_OFFLINE"][0], ns["PKG_CLI_LOCKED"][0]), (1, 1))
        tail = ["pa", "run", "x.py", "--offline"]
        self.assertEqual(filter_args(tail), tail)
        self.assertEqual((ns["PKG_CLI_OFFLINE"][0], ns["PKG_CLI_LOCKED"][0]), (0, 0))

    def test_request_target_facts(self):
        import os
        from unittest.mock import patch
        ns = self.ns
        with patch.dict(os.environ, {}, clear=True):
            expected = "x86_64-win64" if os.name == "nt" else "x86_64-sysv"
            self.assertEqual(ns["pc_default_target"](), expected)
        for raw in ("", "x64-wrong"):
            with patch.dict(os.environ, {"PYADAMAS_TARGET": raw}):
                self.assertEqual(ns["pc_default_target"](), "")
                with self.assertRaisesRegex(ValueError, "unknown target"):
                    ns["target_spec"](raw)
                with self.assertRaisesRegex(ValueError, "unknown target"):
                    ns["bind_output_plan_target"](ns["OutputPlan"](), raw)
                with patch.dict(ns, {"cli_err": lambda message: None}):
                    for cmd in ("asm", "check", "build", "run"):
                        self.assertEqual(ns["cli_cmd_" + cmd](["test.py"], 0), 2)
                        self.assertEqual(ns["cli_cmd_" + cmd](["--target=" + raw, "test.py"], 0), 2)
        build = ns["BuildContext"](ns["OptOptions"]())
        for name, bits, system, eh, profile in (("win64", 32, "windows", False, "full"),
                                                ("arm64", 64, "linux", False, "scalar"),
                                                ("sysv", 64, "linux", True, "full")):
            ns["pc_bind_target"](build, name)
            facts = build.lower.target
            self.assertEqual((facts.long_bits, facts.os_name, facts.zero_cost_eh, facts.runtime_profile),
                             (bits, system, eh, profile))
            self.assertEqual(build.tools.target, build.target)
            self.assertEqual(ns["mod_const_row"](build.lower, "os", "name").endswith("snt"), system == "windows")

    def test_interleaved_classes_targets_and_recovery(self):
        # Suspend A after analysis, lower B with incompatible names and slots,
        # then fail a third analysis before resuming A. No process boundary.
        with tempfile.TemporaryDirectory() as temp:
            a = Path(temp) / "a.py"
            b = Path(temp) / "b.py"
            first = ("class Box:\n    def read(self) -> int:\n        return sizeof(long)\n"
                     "class Child(Box):\n    def read(self) -> int:\n        return super().read() + 1\n"
                     "print(Child().read())\n")
            second = ("class Box:\n    def other(self) -> int:\n        return sizeof(long)\n"
                      "print(Box().other())\n")
            baseline = self.finish(self.prepare(a, first, 0, 0))
            pending = self.prepare(a, first, 0, 0)
            other = self.prepare(b, second, 1, 2)
            self.assertIn("const.int 4", self.finish(other))
            self.assertIn("const.int 8", baseline)
            with self.assertRaisesRegex(ValueError, "duplicate class"):
                self.prepare(b, "class Box:\n    pass\nclass Box:\n    pass\n", 1, 0)
            self.assertNotIn("other", pending[0].imports.registry.slot_index)
            self.assertEqual(self.finish(pending), baseline)

    def test_free_names_are_known_before_emission(self):
        with tempfile.TemporaryDirectory() as temp:
            state = self.prepare(Path(temp) / "capture.py",
                                 "def outer(x: int) -> int:\n"
                                 "    def add(y: int) -> int:\n        return x + y\n"
                                 "    return add(1)\nprint(outer(4))\n", 0, 0)
            model = state[0].semantic
            child = model.signatures[model.names.index("add")]
            self.assertEqual(child.free_names, ["x"])
            self.finish(state)
            self.assertEqual(child.free_names, ["x"])

    def test_global_types_are_published_before_emission(self):
        with tempfile.TemporaryDirectory() as temp:
            source = ("def write() -> None:\n    global y\n    y = 2\n"
                      "def read() -> int:\n    local = y + 1\n    return local\n"
                      "write()\nprint(read())\n")
            state = self.prepare(Path(temp) / "global_read.py", source, 0, 0)
            module = state[0]
            self.assertEqual(module.fn_info[1].locals.type_of("local"), "int")
            self.assertEqual(module.fn_info[0].locals.declared_globals, ["y"])
            self.assertNotIn("y", module.body_plans[1].order)
            self.finish(state)
            self.assertEqual(module.globals_n.count("y"), 1)

    def test_identity_and_repeated_nested_names(self):
        with tempfile.TemporaryDirectory() as temp:
            source = ("def left(x: int) -> int:\n"
                      "    def inner() -> int:\n        return x\n    return inner()\n"
                      "def right(x: str) -> str:\n    label = __name__\n"
                      "    def inner() -> str:\n        return x\n    return inner()\n"
                      "print(left(2), right('b'))\n")
            state = self.prepare(Path(temp) / "nested.py", source, 0, 0)
            model = state[0].semantic
            self.assertEqual([info.locals.type_of("x") for name, info in
                              zip(model.names, model.signatures) if name == "inner"], ["int", "str"])
            self.assertEqual(model.signatures[model.names.index("right")].locals.type_of("label"), "str")
            self.finish(state)

    def test_body_facts_are_ready_before_ir(self):
        from unittest.mock import patch
        source = ("class Counter:\n"
                  "    def plus(self, x: int) -> int:\n        y = x + 1\n        return y\n"
                  "def make(x: int) -> int:\n    y = x + 1\n"
                  "    def inner() -> int:\n        return y + 1\n    return inner()\n"
                  "def stream(x: int):\n    y = x + 1\n    yield y\n"
                  "async def run(x: int) -> int:\n    y = x + 1\n    return y\n"
                  "print(Counter().plus(make(1)))\n")
        with tempfile.TemporaryDirectory() as temp:
            ns = self.ns
            def forbidden(*args, **kwargs):
                self.fail("emission attempted to rerun function analysis")
            state = self.prepare(Path(temp) / "body.py", source, 0, 0)
            module = state[0]
            model = module.semantic
            self.assertEqual(len(module.funcs), 1)  # only the entry block
            self.assertEqual(len(module.imports.scopes), 1)
            plans = [module.body_plans[model.names.index(name) + 1]
                     for name in ("make", "stream", "run")]
            plans.append(module.imports.registry.items[0].body_plans[0])
            for plan in plans:
                self.assertEqual(plan.facts.type_of("y"), "int")
                self.assertIn("y", plan.order)
            self.assertEqual([(c.name, c.slot) for c in plans[0].cells], [("y", -1)])
            self.assertTrue(model.binary_results)
            snapshots = [plan.facts.type_ids[:] for plan in plans]
            with patch.dict(ns, {name: forbidden for name in (
                "infer_stmts", "refine_empty_locals", "compute_child_caps", "analyze_body",
                "resolve_binary_type", "hoist_handler_cells",
            )}):
                self.finish(state)
            self.assertEqual(snapshots, [plan.facts.type_ids for plan in plans])
            self.assertEqual(plans[0].cells[0].slot, -1)
            self.assertEqual(len(module.imports.scopes), 1)

    def test_legacy_options_do_not_leak_into_cli(self):
        ns = self.ns
        opt = ns["OptOptions"]()
        for arg in ("--opt-level=2", "--opt-report", "--opt-strict"):
            self.assertTrue(ns["opt_cli_parse"](arg, opt))
        legacy, fresh = ns["BuildContext"](opt), ns["cli_request"]()
        self.assertEqual((legacy.level, legacy.passes, legacy.strict, legacy.report),
                         ("2", "pipe", True, True))
        self.assertEqual((fresh.level, fresh.passes, fresh.strict, fresh.report),
                         ("2", "pipe", False, False))


if __name__ == "__main__":
    unittest.main()
