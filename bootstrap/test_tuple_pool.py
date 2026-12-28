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
        reuse = body("rt_core_unknown.c", "pa_tuple_inline_finish")
        self.assertIn("rc_index_put_leaf(", reuse)
        recycle = body("rt_core.c", "tuple_itup_pool_put")
        deletion = recycle.index("rc_index_del_leaf(h);")
        for sink in ("PA_DBG_FREE(h)", "free(h)", "h->next = pa_tuple_itup_pool"):
            self.assertLess(deletion, recycle.index(sink))

    def test_direct_suffix_and_handoff_require_disabled_index(self):
        suffix = body("rt_list.c", "pa_list_self_suffix")
        guard = suffix.split("#ifndef PYADAMAS_ALLOC_DEBUG", 1)[1].split("{", 1)[0]
        self.assertIn("pa_rc_slow_mode == 0 && rc_index_off", " ".join(guard.split()))
        self.assertIn("return self_suffix_general(l, lo, hi);", suffix)
        self.assertIn("pa_rc_dec_heap_slice_fast(", body("rt_list.c", "self_suffix_general"))
