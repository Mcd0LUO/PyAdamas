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

    def test_reject_wrong_binding(self):
        rows = [["entry", "T", "20"], ["pilot", "t", "30"]]
        with patch.object(pilot, "symbols", return_value=rows):
            with self.assertRaises(ValueError):
                pilot.check_binding(None, {"entry": "pilot"})

    def test_signed_domain(self):
        values = pilot.test_values()
        self.assertEqual((values[0], values[-1]), (-(1 << 63), (1 << 63) - 1))
        self.assertEqual(pilot.expected([values[0], 0, -3]), "64 1\n0 0\n2 2\n")


if __name__ == "__main__":
    unittest.main()
