"""Guard the live-index contract across tuple pool shortcuts."""

from pathlib import Path
import re
import unittest


RUNTIME = Path(__file__).resolve().parents[1] / "runtime"


def body(file, name):
    source = (RUNTIME / file).read_text(encoding="utf-8")
    signature = re.search(rf"^[a-zA-Z_][^;{{}}]* {name}[(][^;{{}}]*[{{]", source, re.MULTILINE)
    return re.split(r"^}", source[signature.end():], maxsplit=1, flags=re.MULTILINE)[0]


class TuplePoolTest(unittest.TestCase):
    def test_final_release_uses_common_pool_entry(self):
        for name in ("rc_release_zeroed", "pa_rc_dec_heap_slice_fast"):
            with self.subTest(name=name):
                release = body("rt_rc.c", name).split("PYADAMAS_RC_ITUPLE", 1)[1]
                self.assertIn("tuple_itup_pool_put(h);", release.split("}", 1)[0])

    def test_leaf_index_pair_including_full_pool_and_debug_free(self):
        reuse = body("../bootstrap/runtime_selfhost_core_unknown_finish.c", "pa_tuple_inline_finish")
        self.assertIn("rc_index_put_leaf(", reuse)
        recycle = body("../bootstrap/runtime_selfhost_core_finish.c", "tuple_itup_pool_put")
        deletion = recycle.index("rc_index_del_leaf(h);")
        for sink in ("PA_DBG_FREE(h)", "free(h)", "h->next = pa_tuple_itup_pool"):
            self.assertLess(deletion, recycle.index(sink))

    def test_direct_suffix_and_handoff_require_disabled_index(self):
        source = (RUNTIME / "selfhost/list_mod.py").read_text(encoding="utf-8")
        match = re.search(r"^def pa_list_self_suffix\([^)]*\)[^:]*:\n((?:    .*\n|\n)+)", source, re.MULTILINE)
        self.assertIsNotNone(match)
        suffix = match.group(1)
        self.assertNotIn("pa_tuple_itup_pool", suffix)
        self.assertIn("rt.pa_rc_dec_heap_slice_fast(", suffix)
        self.assertIn("rt.pa_rc_dec_heap_batch_ranges(", suffix)
