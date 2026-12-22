"""Conservative memory-effect, alias and intra-block token tests."""
from pathlib import Path
import sys
import unittest


class MemorySSATests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
        try:
            import selfhost_manifest
            cls.ir = selfhost_manifest.load_ir_reference()
        finally:
            sys.path.pop(0)

    def parse(self, text):
        return self.ir["ir_parse_text"](text)

    def test_inst_effects_read_write_unknown_exception_allocate(self):
        ir = self.ir
        effect = ir["ir_memory_inst_effect"]
        R = ir["MEM_EFFECT_READ"]
        W = ir["MEM_EFFECT_WRITE"]
        U = ir["MEM_EFFECT_UNKNOWN_CALL"]
        E = ir["MEM_EFFECT_EXCEPTION"]
        A = ir["MEM_EFFECT_ALLOCATE"]
        ESC = ir["MEM_EFFECT_ESCAPE"]
        UNK = ir["MEM_EFFECT_UNKNOWN"]
        ALL = ir["mem_all_effects"]()
        cases = [
            ("%0 = const.int 1", 0),
            ("%0 = bin.add %1, %2  ; int", 0),
            ("%0 = bin.add %1, %2  ; float", 0),
            ("%0 = bin.add %1, %2  ; str", ALL),
            ("%0 = bin.mul %1, %2  ; str", ALL),
            ("%0 = bin.add %1, %2", ALL),
            ("%0 = bin.div %1, %2  ; int", E | A),
            ("%0 = bin.shl %1, %2  ; int", E | A),
            ("%0 = un.neg %1  ; int", 0),
            ("%0 = un.neg %1  ; unknown", ALL),
            ("%0 = cmp.lt %1, %2", 0),
            ("%0 = convert %1", E | A),
            ("%0 = load.slot s0", R),
            ("store.slot s0, %0", W),
            ("%0 = load.global g0", R),
            ("store.global g0, %0", W),
            ("%0 = load.extern v0", R),
            ("store.extern v0, %0", W),
            ("%0 = index.get %1[%2]", R | E),
            ("%0 = index.get.unchecked %1[%2]", R),
            ("index.set %1[%2] = %3", W | E),
            ("index.set.unchecked %1[%2] = %3", W),
            ("%0 = field.get %1+8", R),
            ("field.set %1+8 = %2", W),
            ("%0 = ptr.load %1", R),
            ("ptr.store %1[%2] = %3", W),
            ("%0 = len %1", R),
            ("%0 = list.new{}", A),
            ("%0 = obj.new c0", A),
            ("%0 = struct.new 16", A),
            ("%0 = gen.new g0", A),
            ("%0 = slot.addr s0", ESC),
            ("%0 = field.addr %1+8", ESC),
            ("_ = call.rt pa_rc_mark()", R | W),
            ("_ = call.rt pa_list_append(%0, %1, %2)", R | W | E | A),
            ("_ = call.rt pa_undeclared(%0)", ALL),
            ("_ = call.extern ext(%0)", ALL),
            ("_ = call %0(%1)", ALL),
            ("%0 = vcall %1[0](%2)", ALL),
            ("_ = import.module m0", ALL),
            ("_ = setjmp %0", ALL),
            ("%0 = call.direct f1()", R | W | E),
            ("%0 = call.direct f9()", ALL),
            ("eh.landing.pad", E),
            ("eh.begin", E),
            ("%0 = gen.state %1", R),
            ("gen.set %0, s0, %1", W),
            ("%0 = gen.yield %1, state=0", R | W | E | UNK),
        ]
        for text, expected in cases:
            with self.subTest(inst=text):
                ins = ir["ir_parse_inst"](text)
                self.assertEqual(effect(ins, 2), expected)
        for base, op in (("%0 = bin.add %1, %2  ; int", "bin.future"),
                         ("%0 = cmp.eq %1, %2  ; bool", "cmp.future"),
                         ("%0 = un.neg %1  ; int", "un.future")):
            with self.subTest(unknown_op=op):
                future = ir["ir_parse_inst"](base)
                future.op = op
                self.assertEqual(effect(future, 2), ALL)
        self.assertTrue(ALL & U)
        self.assertTrue(ir["mem_effect_clobbers"](E))
        self.assertTrue(ir["mem_effect_barrier"](W))
        self.assertFalse(ir["mem_effect_barrier"](R))

    def test_alias_classes_keep_dynamic_and_unknown_may(self):
        ir = self.ir
        alias = ir["mem_alias"]
        NO = ir["MEM_ALIAS_NO"]
        MAY = ir["MEM_ALIAS_MAY"]
        MUST = ir["MEM_ALIAS_MUST"]
        s0 = ir["mem_slot_location"](0)
        s1 = ir["mem_slot_location"](1)
        g0 = ir["mem_global_location"](0)
        g1 = ir["mem_global_location"](1)
        v0 = ir["mem_extern_location"](0)
        v1 = ir["mem_extern_location"](1)
        heap = ir["mem_heap_location"](3)
        heap2 = ir["mem_heap_location"](-1)
        unknown = ir["mem_unknown_location"]()
        self.assertEqual(alias(s0, s0), MUST)
        self.assertEqual(alias(s0, s1), NO)
        self.assertEqual(alias(g0, g0), MUST)
        self.assertEqual(alias(g0, g1), NO)
        bad_slot = ir["mem_slot_location"](-1)
        bad_global = ir["mem_global_location"](-1)
        self.assertEqual(alias(v0, v0), MAY)
        self.assertEqual(alias(v0, v1), MAY)
        self.assertEqual(alias(s0, g0), NO)
        self.assertEqual(alias(g0, v0), MAY)
        self.assertEqual(alias(s0, v0), MAY)
        self.assertEqual(alias(bad_slot, s0), MAY)
        self.assertEqual(alias(bad_slot, bad_slot), MAY)
        self.assertEqual(alias(bad_global, g0), MAY)
        self.assertEqual(alias(bad_global, bad_global), MAY)
        self.assertEqual(alias(s0, heap), MAY)
        self.assertEqual(alias(g0, heap), MAY)
        self.assertEqual(alias(heap, heap2), MAY)
        self.assertEqual(alias(unknown, s0), MAY)
        self.assertEqual(alias(unknown, unknown), MAY)
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  return %0\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        self.assertEqual(ssa.may_alias(ir["mem_slot_location"](99), s0), MAY)
        self.assertEqual(ssa.may_alias(ir["mem_slot_location"](-1), s0), MAY)
        self.assertEqual(ssa.may_alias(ir["mem_global_location"](0),
                                      ir["mem_global_location"](0)), MAY)

    def test_intra_block_tokens_and_reaching_defs(self):
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = load.slot s1  ; int\n"
            "  store.slot s0, %0\n"
            "  return %1\n"
            "}\n")
        ir = self.ir
        ssa = ir["ir_memory_ssa"](m, 0)
        self.assertEqual(len(ssa.accesses), 4)
        self.assertEqual(ssa.tokens[0].kind, ir["MEM_TOKEN_ENTRY"])
        self.assertEqual(ssa.tokens[1].kind, ir["MEM_TOKEN_DEF"])
        self.assertEqual(ssa.tokens[2].kind, ir["MEM_TOKEN_USE"])
        self.assertEqual(ssa.tokens[3].kind, ir["MEM_TOKEN_USE"])
        self.assertEqual(ssa.tokens[4].kind, ir["MEM_TOKEN_DEF"])
        self.assertEqual(ssa.block_entry[0], 0)
        self.assertEqual(ssa.block_exit[0], 4)
        self.assertEqual(ssa.accesses[0].before, 0)
        self.assertEqual(ssa.accesses[0].after, 1)
        self.assertEqual(ssa.accesses[1].before, 1)
        self.assertEqual(ssa.accesses[1].use_token, 2)
        self.assertEqual(ssa.accesses[1].def_token, -1)
        s0 = ir["mem_slot_location"](0)
        s1 = ir["mem_slot_location"](1)
        self.assertEqual(ssa.reaching_token(1, s0), 1)
        self.assertEqual(ssa.reaching_token(2, s1), 0)
        self.assertEqual(ssa.reaching_token(3, s0), 1)
        self.assertEqual(ssa.may_alias(s0, s1), ir["MEM_ALIAS_NO"])
        self.assertTrue(ssa.access_may_read(1, s0))
        self.assertFalse(ssa.access_may_write(1, s0))

    def test_unknown_call_and_exception_clobber_versions(self):
        ir = self.ir
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  _ = call.rt pa_list_append(%0, %0, %0)\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        s0 = ir["mem_slot_location"](0)
        self.assertEqual(len(ssa.accesses), 3)
        self.assertEqual(ssa.tokens[3].kind, ir["MEM_TOKEN_CLOBBER"])
        self.assertEqual(ssa.reaching_token(2, s0), 3)
        self.assertFalse(ssa.store_dead_in_block(0))
        m2 = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = bin.div %0, %0  ; int\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        ssa2 = ir["ir_memory_ssa"](m2, 0)
        self.assertEqual(ssa2.reaching_token(2, s0), 2)
        self.assertEqual(ssa2.tokens[2].kind, ir["MEM_TOKEN_CLOBBER"])
        self.assertFalse(ssa2.store_dead_in_block(0))

    def test_dynamic_container_write_is_may_alias_clobber(self):
        ir = self.ir
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s1  ; list[int]\n"
            "  index.set.unchecked %1[%0] = %0\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        s0 = ir["mem_slot_location"](0)
        self.assertEqual(len(ssa.accesses), 4)
        heap = ssa.accesses[2].writes[0]
        self.assertEqual(heap.kind, "heap")
        self.assertEqual(ssa.may_alias(heap, s0), ir["MEM_ALIAS_MAY"])
        self.assertEqual(ssa.tokens[ssa.accesses[2].after].kind, ir["MEM_TOKEN_CLOBBER"])
        self.assertEqual(ssa.reaching_token(3, s0), ssa.accesses[2].after)
        self.assertFalse(ssa.store_dead_in_block(0))

    def test_pointer_into_slot_resolves_and_aliases(self):
        ir = self.ir
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 7  ; int\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  ptr.store %1[%0] = %0\n"
            "  %2 = ptr.load %1[%0]  ; int\n"
            "  return %2\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        s0 = ir["mem_slot_location"](0)
        s1 = ir["mem_slot_location"](1)
        store = ssa.accesses[1]
        load = ssa.accesses[2]
        self.assertEqual(len(store.writes), 1)
        self.assertEqual(store.writes[0].kind, "slot")
        self.assertEqual(store.writes[0].ident, 0)
        self.assertTrue(ssa.access_may_write(1, s0))
        self.assertFalse(ssa.access_may_write(1, s1))
        self.assertTrue(ssa.access_may_read(2, s0))
        self.assertEqual(ssa.reaching_token(2, s0), ssa.accesses[1].after)
        self.assertEqual(ssa.tokens[ssa.accesses[1].after].kind, ir["MEM_TOKEN_DEF"])

    def test_block_merge_single_pred_vs_join_and_landing_pad(self):
        ir = self.ir
        single = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](single, 0)
        s0 = ir["mem_slot_location"](0)
        self.assertEqual(ssa.block_entry[1], ssa.block_exit[0])
        self.assertEqual(ssa.reaching_token(1, s0), ssa.block_exit[0])
        join = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (left):\n"
            "  store.slot s0, %0\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  store.slot s0, %0\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        ssa2 = ir["ir_memory_ssa"](join, 0)
        self.assertEqual(ssa2.block_entry[1], ssa2.block_exit[0])
        self.assertEqual(ssa2.block_entry[2], ssa2.block_exit[0])
        self.assertEqual(ssa2.tokens[ssa2.block_entry[3]].kind, ir["MEM_TOKEN_MERGE"])
        self.assertEqual(ssa2.reaching_token(len(ssa2.accesses) - 1, s0), ssa2.block_entry[3])
        landing = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  eh.begin\n"
            "  jump bb1\n"
            "bb1 (land):\n"
            "  eh.landing.pad\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        ssa3 = ir["ir_memory_ssa"](landing, 0)
        self.assertEqual(ssa3.tokens[ssa3.block_entry[1]].kind, ir["MEM_TOKEN_CLOBBER"])
        self.assertEqual(ssa3.tokens[ssa3.block_entry[1]].block, 1)

    def test_cross_block_diamond_merge_and_one_sided_write(self):
        ir = self.ir
        s0 = ir["mem_slot_location"](0)
        common = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (left):\n"
            "  %1 = load.slot s0  ; int\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  %2 = load.slot s0  ; int\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %3 = load.slot s0  ; int\n"
            "  return %3\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](common, 0)
        self.assertEqual(ssa.tokens[ssa.block_entry[3]].kind, ir["MEM_TOKEN_MERGE"])
        token_id = ssa.reaching_token(3, s0)
        self.assertEqual(ssa.token_kind(token_id), ir["MEM_TOKEN_DEF"])
        self.assertEqual(token_id, ssa.block_exit[0])
        self.assertTrue(ssa.token_is_def(token_id))
        self.assertEqual(ssa.reaching_def_access(3, s0), 0)
        both = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (left):\n"
            "  store.slot s0, %0\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  store.slot s0, %0\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        both_ssa = ir["ir_memory_ssa"](both, 0)
        both_token = both_ssa.reaching_token(len(both_ssa.accesses) - 1, s0)
        self.assertEqual(both_ssa.token_kind(both_token), ir["MEM_TOKEN_MERGE"])
        self.assertEqual(both_token, both_ssa.block_entry[3])
        one_sided = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  branch %0, bb1, bb2\n"
            "bb1 (left):\n"
            "  store.slot s0, %0\n"
            "  jump bb3\n"
            "bb2 (right):\n"
            "  %1 = load.slot s0  ; int\n"
            "  jump bb3\n"
            "bb3 (join):\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        one_ssa = ir["ir_memory_ssa"](one_sided, 0)
        one_token = one_ssa.reaching_token(len(one_ssa.accesses) - 1, s0)
        self.assertEqual(one_ssa.token_kind(one_token), ir["MEM_TOKEN_MERGE"])
        self.assertEqual(one_token, one_ssa.block_entry[3])
        self.assertNotEqual(one_token, one_ssa.block_exit[0])

    def test_cross_block_loop_backedge_write_and_no_write(self):
        ir = self.ir
        s0 = ir["mem_slot_location"](0)
        for body in ("  store.slot s0, %2\n  jump bb1\n",
                     "  jump bb1\n"):
            with self.subTest(body=body.strip()):
                m = self.parse(
                    "func f0 sample() -> int {\n"
                    "  slots: s0=int\n"
                    "bb0 (entry):\n"
                    "  %0 = const.int 1  ; int\n"
                    "  store.slot s0, %0\n"
                    "  jump bb1\n"
                    "bb1 (head):\n"
                    "  %1 = load.slot s0  ; int\n"
                    "  %2 = const.int 0  ; int\n"
                    "  branch %2, bb2, bb3\n"
                    "bb2 (body):\n" + body +
                    "bb3 (exit):\n"
                    "  %3 = load.slot s0  ; int\n"
                    "  return %3\n"
                    "}\n")
                ssa = ir["ir_memory_ssa"](m, 0)
                merge = ssa.block_entry[1]
                self.assertEqual(ssa.token_kind(merge), ir["MEM_TOKEN_MERGE"])
                head_load = ssa.reaching_token(1, s0)
                exit_load = ssa.reaching_token(len(ssa.accesses) - 1, s0)
                self.assertEqual(head_load, merge)
                self.assertEqual(exit_load, merge)
                self.assertNotEqual(head_load, ssa.block_exit[0])

    def test_cross_block_unknown_call_and_eh_barriers(self):
        ir = self.ir
        s0 = ir["mem_slot_location"](0)
        call_barrier = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  _ = call.rt pa_list_append(%0, %0, %0)\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        call_ssa = ir["ir_memory_ssa"](call_barrier, 0)
        call_token = call_ssa.reaching_token(len(call_ssa.accesses) - 1, s0)
        self.assertEqual(call_ssa.token_kind(call_token), ir["MEM_TOKEN_CLOBBER"])
        eh = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  eh.begin\n"
            "  jump bb1\n"
            "bb1 (try):\n"
            "  %1 = load.slot s0  ; int\n"
            "  jump bb2\n"
            "bb2 (handler):\n"
            "  eh.landing.pad\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        eh_ssa = ir["ir_memory_ssa"](eh, 0)
        for index in (2, 3):
            token = eh_ssa.reaching_token(index, s0)
            self.assertEqual(eh_ssa.token_kind(token), ir["MEM_TOKEN_CLOBBER"])
            self.assertNotEqual(token, eh_ssa.block_exit[0])

    def test_scalar_local_slot_load_and_store_helpers(self):
        ir = self.ir
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  store.slot s1, %0\n"
            "  %2 = load.slot s1  ; int\n"
            "  return %2\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        self.assertEqual(ssa.scalar_local_slot_store(0), 0)
        self.assertEqual(ssa.scalar_local_slot_load(1), 0)
        self.assertEqual(ssa.scalar_local_slot_store(2), 1)
        self.assertEqual(ssa.scalar_local_slot_load(3), 1)
        self.assertEqual(ssa.reaching_def_access(1, ir["mem_slot_location"](0)), 0)
        self.assertEqual(ssa.reaching_def_access(3, ir["mem_slot_location"](1)), 2)
        self.assertEqual(ssa.reaching_def_access(1, ir["mem_heap_location"](-1)), -1)
        self.assertEqual(ssa.reaching_def_access(1, ir["mem_unknown_location"]()), -1)
        self.assertEqual(ssa.reaching_def_access(1, ir["mem_slot_location"](1)), -1)
        self.assertEqual(ssa.reaching_def_access(1, ir["mem_extern_location"](0)), -1)
        rmw = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = slot.addr s0  ; ptr\n"
            "  struct.copy %0, 16\n"
            "  %1 = load.slot s0  ; int\n"
            "  return %1\n"
            "}\n")
        rmw_ssa = ir["ir_memory_ssa"](rmw, 0)
        self.assertEqual(rmw_ssa.token_kind(rmw_ssa.reaching_token(2, ir["mem_slot_location"](0))),
                         ir["MEM_TOKEN_DEF"])
        self.assertEqual(rmw_ssa.reaching_def_access(2, ir["mem_slot_location"](0)), -1)
        addressed = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  store.slot s0, %0\n"
            "  %2 = load.slot s0  ; int\n"
            "  return %2\n"
            "}\n")
        addressed_ssa = ir["ir_memory_ssa"](addressed, 0)
        self.assertEqual(addressed_ssa.scalar_local_slot_store(1), -1)
        self.assertEqual(addressed_ssa.scalar_local_slot_load(2), -1)
        non_scalar = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  store.slot s0, %0\n"
            "  return %0\n"
            "}\n")
        non_ssa = ir["ir_memory_ssa"](non_scalar, 0)
        self.assertEqual(non_ssa.scalar_local_slot_load(0), -1)
        self.assertEqual(non_ssa.scalar_local_slot_store(1), -1)

    def test_chained_no_write_diamonds_bounded_resolution(self):
        ir = self.ir
        s0 = ir["mem_slot_location"](0)
        for layers in (32, 128):
            with self.subTest(layers=layers):
                rows = [
                    "func f0 sample() -> int {",
                    "  slots: s0=int",
                    "bb0 (entry):",
                    "  %0 = const.int 1  ; int",
                    "  branch %0, bb1, bb2",
                ]
                k: int = 0
                while k < layers:
                    left: int = 3 * k + 1
                    right: int = 3 * k + 2
                    join: int = 3 * k + 3
                    rows.append("bb" + str(left) + " (left):")
                    rows.append("  jump bb" + str(join))
                    rows.append("bb" + str(right) + " (right):")
                    rows.append("  jump bb" + str(join))
                    rows.append("bb" + str(join) + " (join):")
                    if k + 1 < layers:
                        rows.append("  branch %0, bb" + str(3 * (k + 1) + 1) +
                                    ", bb" + str(3 * (k + 1) + 2))
                    else:
                        rows.append("  %1 = load.slot s0  ; int")
                        rows.append("  return %1")
                    k += 1
                rows.append("}")
                m = self.parse("\n".join(rows) + "\n")
                ssa = ir["ir_memory_ssa"](m, 0)
                self.assertEqual(len(ssa.accesses), 1)
                last: int = 3 * layers
                token = ssa.reaching_token(0, s0)
                self.assertEqual(ssa.token_kind(token), ir["MEM_TOKEN_MERGE"])
                self.assertEqual(token, ssa.block_entry[last])

    def test_dead_store_is_strictly_local_and_conservative(self):
        ir = self.ir
        m = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int s1=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  store.slot s0, %0\n"
            "  store.slot s1, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  store.slot s0, %0\n"
            "  return %1\n"
            "}\n")
        ssa = ir["ir_memory_ssa"](m, 0)
        self.assertTrue(ssa.store_dead_in_block(0))
        self.assertFalse(ssa.store_dead_in_block(1))
        self.assertFalse(ssa.store_dead_in_block(3))
        pure = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  %1 = bin.add %0, %0  ; int\n"
            "  store.slot s0, %1\n"
            "  return %1\n"
            "}\n")
        self.assertTrue(ir["ir_memory_ssa"](pure, 0).store_dead_in_block(0))
        for extra in ("  %1 = load.slot s0  ; int\n",
                      "  _ = call.rt pa_rc_mark()\n",
                      "  index.set.unchecked %0[%0] = %0\n",
                      "  %1 = bin.div %0, %0  ; int\n",
                      "  %1 = bin.add %0, %0\n",
                      "  %1 = bin.add %0, %0  ; str\n",
                      "  %1 = list.new{}  ; list[int]\n"):
            with self.subTest(extra=extra):
                blocked = self.parse(
                    "func f0 sample() -> int {\n"
                    "  slots: s0=int\n"
                    "bb0 (entry):\n"
                    "  %0 = const.int 1  ; int\n"
                    "  store.slot s0, %0\n" + extra +
                    "  store.slot s0, %0\n"
                    "  return %0\n"
                    "}\n")
                self.assertFalse(ir["ir_memory_ssa"](blocked, 0).store_dead_in_block(0))
        dynamic = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = const.int 0  ; int\n"
            "  %1 = load.slot s0  ; list[int]\n"
            "  index.set.unchecked %1[%0] = %0\n"
            "  index.set.unchecked %1[%0] = %0\n"
            "  return %0\n"
            "}\n")
        self.assertFalse(ir["ir_memory_ssa"](dynamic, 0).store_dead_in_block(0))
        cross = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  jump bb1\n"
            "bb1 (next):\n"
            "  store.slot s0, %0\n"
            "  return %0\n"
            "}\n")
        self.assertFalse(ir["ir_memory_ssa"](cross, 0).store_dead_in_block(0))
        addressed = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  store.slot s0, %0\n"
            "  store.slot s0, %0\n"
            "  return %0\n"
            "}\n")
        addressed_ssa = ir["ir_memory_ssa"](addressed, 0)
        self.assertFalse(addressed_ssa.store_dead_in_block(1))
        escaped = self.parse(
            "func f0 sample() -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  _ = call.rt pa_rc_mark(%1)\n"
            "  store.slot s0, %0\n"
            "  store.slot s0, %0\n"
            "  return %0\n"
            "}\n")
        self.assertFalse(ir["ir_memory_ssa"](escaped, 0).store_dead_in_block(2))
        for name, rows in (
            ("global", ("  store.global g0, %0\n", "  store.global g0, %0\n")),
            ("extern", ("  store.extern v0, %0\n", "  store.extern v0, %0\n")),
            ("pointer", ("  ptr.store %0[%0] = %0\n", "  ptr.store %0[%0] = %0\n")),
            ("heap_slot", ("  store.slot s0, %0\n", "  store.slot s0, %0\n")),
            ("unknown_slot", ("  store.slot s0, %0\n", "  store.slot s0, %0\n")),
        ):
            with self.subTest(store_kind=name):
                slot_ty = "list[int]" if name == "heap_slot" else "int"
                if name == "unknown_slot":
                    slot_ty = "unknown"
                bad = self.parse(
                    "func f0 sample() -> int {\n"
                    "  slots: s0=" + slot_ty + "\n"
                    "bb0 (entry):\n"
                    "  %0 = const.int 1  ; int\n" + rows[0] + rows[1] +
                    "  return %0\n"
                    "}\n")
                self.assertFalse(ir["ir_memory_ssa"](bad, 0).store_dead_in_block(0))

    def test_cross_function_memory_summaries(self):
        ir = self.ir
        m = self.parse(
            "func f0 pure() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  return %0\n"
            "}\n"
            "func f1 reader(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n"
            "  return %0\n"
            "}\n"
            "func f2 writer(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = const.int 1  ; int\n"
            "  store.slot s0, %0\n"
            "  return %0\n"
            "}\n"
            "func f3 caller(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.direct f2()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f4 cross() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = call.extern ext()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f5 through(s0:int) -> int {\n"
            "  slots: s0=int\n"
            "bb0 (entry):\n"
            "  %0 = call.direct f4()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f6 rec() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = call.direct f6()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f7 rtunk() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = call.rt pa_undeclared()  ; int\n"
            "  return %0\n"
            "}\n"
            "func f8 dyn(s0:list[int]) -> int {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  %1 = const.int 0  ; int\n"
            "  %2 = index.get.unchecked %0[%1]  ; int\n"
            "  return %2\n"
            "}\n"
            "func f9 dynset(s0:list[int]) -> int {\n"
            "  slots: s0=list[int]\n"
            "bb0 (entry):\n"
            "  %0 = load.slot s0  ; list[int]\n"
            "  %1 = const.int 0  ; int\n"
            "  index.set.unchecked %0[%1] = %1\n"
            "  return %1\n"
            "}\n"
            "func f10 fresh() -> list[int] {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = list.new{}  ; list[int]\n"
            "  return %0\n"
            "}\n")
        summaries = ir["ir_memory_summaries"](m)
        self.assertEqual(len(summaries), 11)
        R = ir["MEM_EFFECT_READ"]
        W = ir["MEM_EFFECT_WRITE"]
        U = ir["MEM_EFFECT_UNKNOWN_CALL"]
        E = ir["MEM_EFFECT_EXCEPTION"]
        A = ir["MEM_EFFECT_ALLOCATE"]
        self.assertEqual(summaries[0].effect, 0)
        self.assertEqual(summaries[1].effect, R)
        self.assertEqual(summaries[2].effect, W)
        self.assertEqual(summaries[3].effect, R | W | E)
        self.assertEqual(summaries[3].calls, [2])
        self.assertTrue(summaries[4].unknown_call())
        self.assertEqual(summaries[5].effect, ir["mem_all_effects"]())
        self.assertEqual(summaries[5].calls, [4])
        self.assertTrue(summaries[5].unknown_call())
        self.assertTrue(summaries[6].recursive)
        self.assertEqual(summaries[6].calls, [6])
        self.assertTrue(summaries[7].unknown_call())
        self.assertEqual(summaries[8].effect, R)
        self.assertEqual(summaries[9].effect, R | W)
        self.assertEqual(summaries[10].effect, A)
        self.assertEqual(ir["ir_memory_function_effects"](m),
                         [s.effect for s in summaries])
        module_ssa = ir["ir_memory_module_ssa"](m)
        self.assertEqual(len(module_ssa), 11)
        self.assertEqual(len(module_ssa[2].accesses), 1)
        self.assertEqual(module_ssa[2].accesses[0].inst.op, "store.slot")

    def test_fresh_heap_field_alias_and_memory_ssa_queries(self):
        ir = self.ir
        MUST = ir["MEM_ALIAS_MUST"]
        NO = ir["MEM_ALIAS_NO"]
        MAY = ir["MEM_ALIAS_MAY"]
        field = ir["mem_heap_field_location"]
        f08 = field(0, 8)
        self.assertEqual(ir["mem_alias"](f08, field(0, 8)), MAY)
        self.assertEqual(ir["mem_alias"](f08, field(0, 16)), MAY)
        self.assertEqual(ir["mem_alias"](f08, field(8, 8)), MAY)
        self.assertEqual(ir["mem_alias"](field(-1, 8), f08), MAY)
        self.assertEqual(ir["mem_alias"](field(0, -1), f08), MAY)
        self.assertEqual(ir["mem_alias"](f08, ir["mem_heap_location"](0)), MAY)
        self.assertEqual(ir["mem_alias"](f08, ir["mem_slot_location"](0)), MAY)
        m = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 sample() -> int {\n"
            "  slots:\n"
            "bb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n"
            "  %1 = const.int 1  ; int\n"
            "  %2 = const.int 2  ; int\n"
            "  field.set %0+8 = %1\n"
            "  %3 = field.get %0+8  ; int\n"
            "  field.set %0+16 = %2\n"
            "  %4 = field.get %0+16  ; int\n"
            "  %5 = field.get %0+8  ; int\n"
            "  %8 = obj.new c0  ; Point\n"
            "  %9 = const.int 3  ; int\n"
            "  field.set %8+8 = %9\n"
            "  %10 = field.get %8+8  ; int\n"
            "  %6 = bin.add %3, %5  ; int\n"
            "  %7 = bin.add %6, %4  ; int\n"
            "  %11 = bin.add %7, %10  ; int\n"
            "  return %11\n"
            "}\n")
        m.class_field_tys = [["int", "int"]]
        ssa = ir["ir_memory_ssa"](m, 0)
        self.assertIn(0, ssa.fresh_objects)
        self.assertIn(8, ssa.fresh_objects)
        self.assertEqual(ssa.fresh_objects[0], [0, 0])
        self.assertEqual(ssa.fresh_objects[8], [0, 8])
        l08 = ssa.accesses[1].writes[0]
        l016 = ssa.accesses[3].writes[0]
        l88 = ssa.accesses[7].writes[0]
        self.assertEqual(l08.kind, "heap.field")
        self.assertEqual(l08.root, 0)
        self.assertEqual(l08.ident, 8)
        self.assertEqual(ssa.accesses[2].reads[0].kind, "heap.field")
        self.assertEqual(ssa.reaching_def_access(2, l08), 1)
        self.assertEqual(ssa.reaching_def_access(4, l016), 3)
        self.assertEqual(ssa.reaching_def_access(5, l08), 1)
        self.assertEqual(ssa.reaching_def_access(8, l88), 7)
        self.assertEqual(ssa.reaching_def_access(2, l016), -1)
        self.assertEqual(ssa.may_alias(l08, l016), NO)
        self.assertEqual(ssa.may_alias(l08, l88), NO)
        self.assertEqual(ssa.may_alias(l08, l08), MUST)
        self.assertEqual(ssa.may_alias(f08, f08), MAY)
        self.assertEqual(ssa.may_alias(l08, f08), MAY)
        self.assertTrue(ssa.token_is_def(ssa.reaching_token(5, l08)))

    def test_fresh_heap_field_negative_roots_and_barriers(self):
        ir = self.ir
        cases = [
            ("escape_return",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> Point {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  return %0\n}\n"),
            ("escape_field_addr",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.addr %0+8  ; ptr\n"
             "  %3 = field.get %0+8  ; int\n  return %3\n}\n"),
            ("redefined",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+8 = %1\n  %0 = obj.new c0  ; Point\n"
             "  %2 = field.get %0+8  ; int\n  return %2\n}\n"),
            ("unaligned",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+4 = %1\n  %2 = field.get %0+4  ; int\n"
             "  return %2\n}\n"),
            ("field_out_of_bounds",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+24 = %1\n  %2 = field.get %0+24  ; int\n"
             "  return %2\n}\n"),
            ("class_name_mismatch",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Other\n  %1 = const.int 1  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  return %2\n}\n"),
            ("value_redefined",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  %1 = const.int 2  ; int\n  field.set %0+8 = %1\n"
             "  %2 = field.get %0+8  ; int\n  return %2\n}\n"),
            ("get_result_redefined",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
             "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
             "  %2 = field.get %0+8  ; int\n  return %2\n}\n"),
            ("loop_identity",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample(s0:int) -> int {\n  slots: s0=int\n"
             "bb0 (entry):\n  %0 = const.int 0  ; int\n  jump bb1\n"
             "bb1 (head):\n  %1 = load.slot s0  ; int\n"
             "  %2 = cmp.lt %0, %1  ; bool\n  branch %2, bb2, bb3\n"
             "bb2 (body):\n  %3 = obj.new c0  ; Point\n"
             "  %4 = const.int 1  ; int\n  field.set %3+8 = %4\n"
             "  %5 = field.get %3+8  ; int\n  %6 = bin.add %0, %5  ; int\n"
             "  jump bb1\nbb3 (exit):\n  %7 = const.int 0  ; int\n  return %7\n}\n"),
            ("irreducible_loop",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample(s0:int) -> int {\n  slots: s0=int\n"
             "bb0 (entry):\n  %0 = const.int 0  ; int\n"
             "  %1 = load.slot s0  ; int\n"
             "  %2 = cmp.lt %0, %1  ; bool\n  branch %2, bb1, bb2\n"
             "bb1 (left):\n  %3 = obj.new c0  ; Point\n"
             "  %4 = const.int 1  ; int\n  field.set %3+8 = %4\n"
             "  %5 = field.get %3+8  ; int\n  jump bb3\n"
             "bb2 (right):\n  jump bb3\n"
             "bb3 (join):\n  %6 = const.int 0  ; int\n"
             "  %7 = cmp.eq %6, %6  ; bool\n  branch %7, bb1, bb4\n"
             "bb4 (exit):\n  %8 = const.int 0  ; int\n  return %8\n}\n"),
            ("eh_barrier",
             "class c0 Point (2 fields, vtable:)\n\n"
             "func f0 sample() -> int {\n  slots:\nbb0 (entry):\n"
             "  eh.begin\n  %0 = obj.new c0  ; Point\n"
             "  %1 = const.int 1  ; int\n  field.set %0+8 = %1\n"
             "  %2 = field.get %0+8  ; int\n  eh.end\n  return %2\n"
             "bb1 (land):\n  eh.landing.pad\n  %3 = const.int 0  ; int\n"
             "  return %3\n}\n"),
        ]
        for name, text in cases:
            with self.subTest(case=name):
                m = self.parse(text)
                m.class_field_tys = [["int", "int"]]
                ssa = ir["ir_memory_ssa"](m, 0)
                self.assertEqual(len(ssa.fresh_objects), 0)
                for acc in ssa.accesses:
                    for loc in acc.reads + acc.writes:
                        self.assertNotEqual(loc.kind, "heap.field")
        two = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 a() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  return %2\n}\n"
            "func f1 b() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  return %2\n}\n")
        two.class_field_tys = [["int", "int"]]
        s0 = ir["ir_memory_ssa"](two, 0)
        s1 = ir["ir_memory_ssa"](two, 1)
        loc0 = s0.accesses[1].writes[0]
        self.assertEqual(s0.may_alias(loc0, loc0), ir["MEM_ALIAS_MUST"])
        self.assertEqual(s1.may_alias(loc0, loc0), ir["MEM_ALIAS_MAY"])
        s0b = ir["ir_memory_ssa"](two, 0)
        self.assertEqual(s0b.may_alias(loc0, loc0), ir["MEM_ALIAS_MAY"])
        self.assertEqual(s0.may_alias(ir["mem_heap_field_location"](99, 8),
                                      ir["mem_heap_field_location"](99, 8)), ir["MEM_ALIAS_MAY"])
        mod_a = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 a() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  return %2\n}\n")
        mod_b = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 b() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  return %2\n}\n")
        mod_a.class_field_tys = [["int", "int"]]
        mod_b.class_field_tys = [["int", "int"]]
        sa = ir["ir_memory_ssa"](mod_a, 0)
        sb = ir["ir_memory_ssa"](mod_b, 0)
        self.assertEqual(sa.may_alias(sa.accesses[1].writes[0], sa.accesses[1].writes[0]),
                         ir["MEM_ALIAS_MUST"])
        self.assertEqual(sb.may_alias(sa.accesses[1].writes[0], sa.accesses[1].writes[0]),
                         ir["MEM_ALIAS_MAY"])
        layout = self.parse(
            "class c0 Point (2 fields, vtable:)\n\n"
            "func f0 layout() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
            "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
            "  return %2\n}\n")
        layout.class_field_tys = [["int"]]
        self.assertEqual(len(ir["ir_memory_ssa"](layout, 0).fresh_objects), 0)
        for op, attr in (("field.get", "guarded_index"), ("field.set", "rw_slot")):
            tagged = self.parse(
                "class c0 Point (2 fields, vtable:)\n\n"
                "func f0 tagged() -> int {\n  slots: s0=int\nbb0 (entry):\n"
                "  %0 = obj.new c0  ; Point\n  %1 = const.int 1  ; int\n"
                "  field.set %0+8 = %1\n  %2 = field.get %0+8  ; int\n"
                "  return %2\n}\n")
            tagged.class_field_tys = [["int", "int"]]
            for ins in tagged.funcs[0].blocks[0].insts:
                if ins.op == op:
                    if attr == "guarded_index":
                        ins.guarded_index = 1
                    else:
                        ins.rw_slot = 0
            self.assertEqual(len(ir["ir_memory_ssa"](tagged, 0).fresh_objects), 0)

    def test_safe_direct_call_preserves_scalar_slot_memoryssa(self):
        ir = self.ir
        m = self.parse(
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        ssa = ir["ir_memory_ssa"](m, 1)
        s0 = ir["mem_slot_location"](0)
        self.assertEqual(ssa.accesses[2].inst.op, "call.direct")
        self.assertEqual(ssa.accesses[2].slot_preserved, 1)
        tok = ssa.accesses[2].def_token
        self.assertEqual(ssa.tokens[tok].kind, ir["MEM_TOKEN_CLOBBER"])
        self.assertEqual(ssa.tokens[tok].slot_preserved, 1)
        self.assertEqual(ssa.reaching_def_access(3, s0), 0)
        self.assertEqual(ssa.reaching_token(3, s0), ssa.accesses[0].def_token)
        addressed = self.parse(
            "func f0 callee() -> int {\n  slots:\nbb0 (entry):\n"
            "  %0 = const.int 1  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = slot.addr s0  ; ptr\n"
            "  %2 = load.slot s0  ; int\n"
            "  %3 = call.direct f0()  ; int\n"
            "  %4 = load.slot s0  ; int\n"
            "  %5 = bin.add %2, %4  ; int\n  return %5\n}\n")
        ssa2 = ir["ir_memory_ssa"](addressed, 1)
        self.assertFalse(ssa2.token_is_def(ssa2.reaching_token(4, s0)))
        wrong = self.parse(
            "func f0 callee(s0:int) -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = load.slot s0  ; int\n  return %0\n}\n"
            "func f1 caller() -> int {\n  slots: s0=int\nbb0 (entry):\n"
            "  %0 = const.int 5  ; int\n  store.slot s0, %0\n"
            "  %1 = load.slot s0  ; int\n"
            "  %2 = call.direct f0()  ; int\n"
            "  %3 = load.slot s0  ; int\n"
            "  %4 = bin.add %1, %3  ; int\n  return %4\n}\n")
        ssa3 = ir["ir_memory_ssa"](wrong, 1)
        self.assertEqual(ssa3.accesses[2].slot_preserved, 0)
        self.assertFalse(ssa3.token_is_def(ssa3.reaching_token(3, s0)))


if __name__ == "__main__":
    unittest.main()
