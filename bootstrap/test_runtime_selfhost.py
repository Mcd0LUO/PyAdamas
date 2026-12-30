"""Small failure-path tests; the pilot itself is the native integration test."""
import unittest
from unittest.mock import patch

if __package__:
    from . import runtime_selfhost as pilot
else:
    import runtime_selfhost as pilot


class RuntimePilot(unittest.TestCase):
    def test_symbol_identity_not_position(self):
        rows = [["pyadamas_fn_12rt_bit_count_9", "t", "4"],
                ["pyadamas_fn_2rt_bit_count_extra_2", "t", "8"]]
        self.assertEqual(pilot.select_function(rows, "rt_bit_count"), rows[0][0])
        for invalid in (rows[1:], rows + [rows[0]]):
            with self.assertRaises(ValueError):
                pilot.select_function(invalid, "rt_bit_count")

    def test_missing_or_duplicated_boundary(self):
        fn = "pyadamas_fn_4rt_bit_length_1"
        body = f"\t.type {fn}, @function\n{fn}:\n\tret\n"
        whole = body + f"\t.size {fn}, .-{fn}\n"
        self.assertIn(body, pilot.leaf_assembly(whole, fn))
        for invalid in (body, whole + whole, whole.replace("ret", "call " + fn)):
            with self.assertRaises(ValueError):
                pilot.leaf_assembly(invalid, fn)

    def test_no_recursive_or_heap_imports(self):
        pilot.check_dependencies({"pa_stack_floor", "pa_recursion_guard"})
        for dep in ("pa_int_bit_count", "pa_int_bit_length", "pa_rc_inc", "main"):
            with self.assertRaises(ValueError):
                pilot.check_dependencies({dep})

    def test_buffer_is_borrowed_and_byte_wide(self):
        source = pilot.HASH_SOURCE.read_text()
        rows = {"pa_hash_value": ("i", "ii")}
        pilot.check_source(source, rows, pilot.HASH_KERNELS)
        for bad in ("data[i] = 0", "data[i] += 1", "alias = data", "return data"):
            with self.assertRaisesRegex(ValueError, "borrowed"):
                pilot.check_source(source.replace("i += 1", bad), rows, pilot.HASH_KERNELS)
        with self.assertRaisesRegex(ValueError, "unexpected scalar arguments"):
            pilot.check_source(source.replace("ptr[u8]", "ptr[int]"), rows, pilot.HASH_KERNELS)

    def test_both_text_buffers_are_read_only(self):
        rows = {"pa_str_eq": ("i", "pp")}
        kernels = {"rt_equal": "pa_str_eq"}
        source = "def rt_equal(a: ptr[u8], b: ptr[u8], n: int) -> int:\n    return a[0] - b[0]"
        pilot.check_source(source, rows, kernels)
        for bad in ("a[0] = 1", "b[0] = 1", "p = b", "return a"):
            with self.assertRaisesRegex(ValueError, "borrowed"):
                pilot.check_source(source.replace("return a[0] - b[0]", bad), rows, kernels)

    def test_fresh_output_is_write_only(self):
        head = "def rt_hex(src: ptr[u8], n: int, dst: ptr[u8], cap: int) -> int:\n"
        rows = {"pa_bytes_hex": ("p", "p")}
        kernels = {"rt_hex": "pa_bytes_hex"}

        def validate(statement):
            pilot.check_source(head + "    " + statement + "\n    return 0", rows, kernels)

        validate("dst[0] = src[0]")
        for invalid in ("src[0] = 1", "dst[0] += 1", "dst[0] = dst[1]", "dst[0:1] = 1",
                        "p = dst", "return dst", "dst = src", "del dst[0]", "pass"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                validate(invalid)

    def test_writer_abi_requires_trailing_capacity(self):
        writers = {name: args for name, (_, _, args) in pilot.TEXT_ABI.items() if "w" in args}
        self.assertEqual(set(writers), {"rt_concat", "rt_slice", "rt_bytes_slice", "rt_hex", "rt_case", "rt_replace"})
        for args in writers.values():
            self.assertTrue(args.endswith("wi"))
            self.assertEqual(args.count("w"), 1)

        word_writers = {name: args for name, (_, _, args) in pilot.CONTAINER_ABI.items() if "o" in args}
        self.assertEqual(set(word_writers), {"rt_reverse_words"})
        for args in word_writers.values():
            self.assertTrue(args.endswith("oi"))
            self.assertEqual(args.count("o"), 1)

    def test_replace_inputs_cannot_be_modified(self):
        source = pilot.TEXT_SOURCE.read_text()
        rows = {name: (sig[0], sig[1:]) for name, sig, _ in pilot.TEXT_ABI.values()}
        pilot.check_source(source, rows, pilot.TEXT_KERNELS)
        for ptr in ("data", "old", "new"):
            invalid = source.replace("out[written + k] = new[k]", f"{ptr}[0] = new[k]")
            with self.subTest(ptr=ptr), self.assertRaisesRegex(ValueError, "read-only"):
                pilot.check_source(invalid, rows, pilot.TEXT_KERNELS)

    def test_transform_bindings_require_both_dispatchers(self):
        code = "0010 <pa_str_method>:\n  11: call 50 <kernel_rt_trim>\n"
        with patch.object(pilot, "run", return_value=code), patch.object(pilot, "check_binding"):
            with self.assertRaisesRegex(ValueError, "kernel_rt_trim.*pa_bytes_method"):
                pilot.verify_calls(pilot.REFERENCE, {}, True)

    def test_trim_set_is_borrowed(self):
        source = "def rt_trim(s: ptr[u8], n: int, chars: ptr[u8], m: int, right: int) -> int:\n    chars[0] = 0\n    return 0"
        with self.assertRaisesRegex(ValueError, "read-only"):
            pilot.check_source(source, {"pa_str_method": ("i", "piiii")}, {"rt_trim": "pa_str_method"})

    def test_scratch_is_private_and_word_sized(self):
        source = pilot.TEXT_SOURCE.read_text()
        rows = {name: (sig[0], sig[1:]) for name, sig, _ in pilot.TEXT_ABI.values()}
        pilot.check_source(source, rows, pilot.TEXT_KERNELS)
        for before, after in (("scratch: ptr[int]", "scratch: ptr[u8]"),
                              ("scratch[0] = 0", "other = scratch"),
                              ("scratch[0] = 0", "pat[0] = 0"),
                              ("scratch[0] = 0", "scratch[0] += 1")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                pilot.check_source(source.replace(before, after), rows, pilot.TEXT_KERNELS)

    def test_missing_kmp_bridge_is_rejected(self):
        with patch.object(pilot, "run", return_value=""), patch.object(pilot, "check_binding"):
            with self.assertRaisesRegex(ValueError, "kernel_rt_kmp"):
                pilot.verify_calls(pilot.REFERENCE, {}, True)

    def test_container_words_are_borrowed_and_write_only(self):
        rows = {name: (sig[0], sig[1:]) for name, sig, _ in pilot.CONTAINER_ABI.values()}
        source = pilot.CONTAINER_SOURCE.read_text()
        pilot.check_source(source, rows, pilot.CONTAINER_KERNELS)
        for before, after in (("out[i] = src[n - 1 - i]", "src[0] = 0"),
                              ("out[i] = src[n - 1 - i]", "return out[0]"),
                              ("total += 1", "data[0] = value"),
                              ("out[i] = src[n - 1 - i]", "other = out")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                pilot.check_source(source.replace(before, after, 1), rows, pilot.CONTAINER_KERNELS)

    def test_range_division_guard_is_scoped(self):
        pilot.check_dependencies({"pa_panic_div0"}, "rt_range_contains")
        for name in ("rt_range_sum", "rt_contains_i64", "rt_list_index"):
            with self.assertRaises(ValueError):
                pilot.check_dependencies({"pa_panic_div0"}, name)

    def test_missing_container_bridge_is_rejected(self):
        with patch.object(pilot, "run", return_value=""), patch.object(pilot, "check_binding"):
            with self.assertRaisesRegex(ValueError, "kernel_rt_range_sum"):
                pilot.verify_calls(pilot.REFERENCE, {}, True)

    def test_reduction_words_and_floats_are_borrowed(self):
        rows = {name: (sig[0], sig[1:]) for name, sig, _, _ in pilot.REDUCE_ABI.values()}
        source = pilot.REDUCE_SOURCE.read_text()
        pilot.check_source(source, rows, pilot.REDUCE_KERNELS)
        for before, after in (("total += data[i]", "data[0] = total"),
                              ("x = data[i]", "data[i] = x"),
                              ("best = data[0]", "data[0] = best")):
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, "read-only"):
                pilot.check_source(source.replace(before, after, 1), rows, pilot.REDUCE_KERNELS)
        with self.assertRaisesRegex(ValueError, "escaped"):
            pilot.check_source(source.replace("t = data[i]", "t = data", 1), rows, pilot.REDUCE_KERNELS)

    def test_read_write_words_are_indexed_only(self):
        rows = {name: (sig[0], sig[1:]) for name, sig, _, _ in pilot.REDUCE_ABI.values()}
        source = pilot.REDUCE_SOURCE.read_text()
        for before, after in (("data[i] = data[j]", "data[0:1] = data[j]"),
                              ("t = data[i]", "t = data[0:1]"),
                              ("data[j] = t", "del data[j]")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                pilot.check_source(source.replace(before, after, 1), rows, pilot.REDUCE_KERNELS)

    def test_minmax_direct_calls_are_o2_only(self):
        code = ("0010 <pyadamas_fn_1check_1>:\n  11: call 50 <pa_list_sum_i64>\n"
                "  12: call 50 <pa_pow_i64>\n")
        aliases = {"pa_list_sum_i64": "pilot_rt_sum_i64", "pa_list_min_i64": "pilot_rt_min_i64",
                   "pa_pow_i64": "pilot_rt_pow"}
        with patch.object(pilot, "run", return_value=code), patch.object(pilot, "check_binding"):
            pilot.verify_calls(pilot.REFERENCE, aliases, False, opt="-O0")
            with self.assertRaisesRegex(ValueError, "no direct call to pa_list_min_i64"):
                pilot.verify_calls(pilot.REFERENCE, aliases, False, opt="-O2")

    def test_formatting_writers_and_u64_contract(self):
        rows = {public: (sig[0], sig[1:]) for _, _, publics in pilot.FORMAT_ABI.values()
                for public, sig in publics}
        source = pilot.FORMAT_SOURCE.read_text()
        pilot.check_source(source, rows, pilot.FORMAT_KERNELS)
        for before, after in (("out[pos] = 48 + x", "out[pos] = out[0]"),
                              ("out[pos] = 48 + x", "alias = out"),
                              ("out[pos] = 48 + x", "return out[0]")):
            with self.subTest(after=after), self.assertRaises(ValueError):
                pilot.check_source(source.replace(before, after, 1), rows, pilot.FORMAT_KERNELS)
        with self.assertRaisesRegex(ValueError, "unexpected scalar arguments"):
            pilot.check_source(source.replace("value: u64", "value: int", 1), rows, pilot.FORMAT_KERNELS)

    def test_probe_only_and_o2_only_direct_calls(self):
        code = "0010 <pyadamas_fn_1check_1>:\n  11: call 50 <pa_pow_i64>\n"
        probe_only = {"pa_i64_to_buf": "pilot_pa_i64_to_buf", "pa_pow_i64": "pilot_rt_pow"}
        o2_only = {"pa_str_concat_i64": "pilot_pa_str_concat_i64", "pa_pow_i64": "pilot_rt_pow"}
        with patch.object(pilot, "run", return_value=code), patch.object(pilot, "check_binding"):
            pilot.verify_calls(pilot.REFERENCE, probe_only, False, opt="-O2")
            with self.assertRaisesRegex(ValueError, "no direct call to pa_i64_to_buf"):
                pilot.verify_calls(pilot.REFERENCE, probe_only, False, probe=True)
            pilot.verify_calls(pilot.REFERENCE, o2_only, False, opt="-O0")
            with self.assertRaisesRegex(ValueError, "no direct call to pa_str_concat_i64"):
                pilot.verify_calls(pilot.REFERENCE, o2_only, False, opt="-O2")

    def test_retire_renames_only_closed_publics(self):
        defined = ["helper", "pa_a", "pa_b"]
        self.assertEqual(pilot.retire_renames(defined, {"pa_b", "pa_c"}), ["pa_b"])

    def test_run_uses_current_reference(self):
        class Result:
            stdout = ""

        calls = []
        def fake(args, **kwargs):
            calls.append(kwargs["env"]["PYADAMAS_RT_O"])
            return Result()
        with patch.object(pilot.subprocess, "run", fake):
            pilot.run("true")
            with patch.object(pilot, "REFERENCE", pilot.ROOT / "custom-rt.o"):
                pilot.run("true")
        self.assertEqual(calls, [str(pilot.REFERENCE), str(pilot.ROOT / "custom-rt.o")])

    def test_text_vectors_include_boundary_and_empty_needle(self):
        inputs, results = pilot.text_vectors()
        rows = dict(zip(inputs.splitlines(), results.splitlines(), strict=True))
        self.assertEqual(rows["0 0 0 0 0"], "1 0 0 0 1 1 1 1")
        self.assertEqual(rows["0 0 3 1 0"], "1 0 -1 -1 1 1 0 1")
        self.assertIn("65 32 3 0 65", rows)
        self.assertIn("65 33 3 0 65", rows)

    def test_pointer_guard_dependencies_are_scoped(self):
        pilot.check_dependencies({"pa_raise", "pa_frame_top"}, "rt_equal")
        with self.assertRaises(ValueError):
            pilot.check_dependencies({"pa_frame_top"}, "rt_gcd")
        with self.assertRaises(ValueError):
            pilot.check_dependencies({"pa_hash_value"}, "rt_equal")

    def test_pointer_scan_mask_is_required_and_unique(self):
        section = '\t.section .data.rel.ro,"aw",@progbits\n'
        mask = ".Lscanmask8:\n\t.quad 0x02\n\t.popsection\n"
        body = "leaq .Lscanmask8(%rip), %rax"
        self.assertIn(".Lscanmask8:", pilot.pointer_metadata(section * 2 + mask, body))
        self.assertEqual(pilot.pointer_metadata(section * 2, "leaq .Lstr0(%rip), %rax"),
                         section)
        for invalid in ("", mask * 2, mask.replace("mask8", "mask9")):
            with self.assertRaisesRegex(ValueError, "scan mask"):
                pilot.pointer_metadata(section * 2 + invalid, body)

    def test_u32_and_float_read_write_pointers(self):
        source = ("def rt_test(state: ptr[u32], data: ptr[float], n: int) -> int:\n"
                  "    state[0] = state[1]\n"
                  "    data[0] = data[1]\n"
                  "    return n\n")
        rows = {"pa_test": ("i", "xri")}
        pilot.check_source(source, rows, {"rt_test": "pa_test"})
        for bad in ("state[0:1] = 0", "data[0:1] = 0.0", "alias = state", "alias = data"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                pilot.check_source(source.replace("return n", bad + "\n    return n"), rows,
                                   {"rt_test": "pa_test"})
        with self.assertRaisesRegex(ValueError, "unexpected scalar arguments"):
            pilot.check_source(source.replace("ptr[u32]", "ptr[uint32]"), rows, {"rt_test": "pa_test"})

    def test_readonly_u32_pointers(self):
        source = ("def rt_ro(a: ptr[u32], b: ptr[u32], n: int) -> int:\n"
                  "    return 0\n")
        rows = {"pa_ro": ("i", "zzi")}
        pilot.check_source(source, rows, {"rt_ro": "pa_ro"})
        for bad in ("a[0] = 1", "b[0] = 1", "alias = a", "return b"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "borrowed|read-only"):
                pilot.check_source(source.replace("return 0", bad + "\n    return 0"), rows, {"rt_ro": "pa_ro"})

    def test_reject_wrong_binding(self):
        rows = [["entry", "T", "20"], ["pilot", "t", "30"]]
        with patch.object(pilot, "symbols", return_value=rows):
            with self.assertRaises(ValueError):
                pilot.check_binding(None, {"entry": "pilot"})

    def test_signed_domain(self):
        values = pilot.test_values()
        self.assertEqual((values[0], values[-1]), (-(1 << 63), (1 << 63) - 1))
        self.assertEqual(pilot.expected([(0, 0), (-3, 2), (2, -1)]),
                         "0 0 0 1 0 0\n2 2 3 9 1 6\n2 1 2 0 1 2\n")
        smallest = -(1 << 63)
        self.assertIn((smallest, -1), pilot.test_pairs())
        self.assertEqual(pilot.signed(abs(smallest)), smallest)

    def test_integer_contract_rejects_wrong_arity(self):
        source = pilot.SOURCE.read_text()
        rows = {public: ("i", "ii" if name in ("rt_gcd", "rt_lcm", "rt_pow") else "i")
                for name, public in pilot.KERNELS.items()}
        with self.assertRaisesRegex(ValueError, "unexpected scalar arguments"):
            pilot.check_source(source.replace("rt_gcd(a: int, b: int)", "rt_gcd(a: int)"), rows)

    def test_float_contract_rejects_wrong_register_class(self):
        kernels = {"rt_isinf": "pa_math_isinf"}
        rows = {"pa_math_isinf": ("i", "f")}
        source = "def rt_isinf(x: float) -> int: return 0"
        pilot.check_source(source, rows, kernels)
        for invalid in (source.replace(": float", ": int"), source.replace("-> int", "-> float")):
            with self.assertRaises(ValueError):
                pilot.check_source(invalid, rows, kernels)

    def test_negative_zero_and_special_inputs(self):
        inputs, results = pilot.probe_vectors([(0, 0)] * 70)
        by_word = {line.split()[-1]: row.split()[-2:]
                   for line, row in zip(inputs.splitlines(), results.splitlines(), strict=True)}
        negative_zero = "8000000000000000"
        self.assertEqual(by_word[negative_zero], [negative_zero, negative_zero])
        self.assertEqual(results.splitlines()[65].split()[6], str(-(1 << 63)))
        self.assertEqual(results.splitlines()[66].split()[6], "0")

    def test_public_wrapper_alone_does_not_prove_kernel_binding(self):
        code = "0010 <main>:\n  11: call 50 <pa_math_isqrt>\n"
        with patch.object(pilot, "run", return_value=code), patch.object(pilot, "check_binding"):
            with self.assertRaisesRegex(ValueError, "missing calls from C boundary"):
                pilot.verify_calls(pilot.REFERENCE, {"pa_math_isqrt": "pilot_rt_isqrt"}, True, probe=True)

    def test_division_guards_are_scoped(self):
        pilot.check_dependencies({"pa_panic_div0"}, "rt_gcd")
        pilot.check_dependencies({"pa_panic_div0", "pa_panic_overflow"}, "rt_lcm")
        for name in ("rt_abs", "rt_pow", "rt_bit_count"):
            with self.assertRaises(ValueError):
                pilot.check_dependencies({"pa_panic_div0"}, name)

    def test_internal_call_does_not_prove_external_binding(self):
        code = "0010 <other>:\n  11: call 50 <pa_pow_i64>\n"
        with patch.object(pilot, "run", return_value=code), patch.object(pilot, "symbols", return_value=[]):
            with self.assertRaisesRegex(ValueError, "no direct call"):
                pilot.verify_calls(pilot.REFERENCE, {"pa_pow_i64": "pilot_rt_pow"}, False, probe=True)


if __name__ == "__main__":
    unittest.main()
