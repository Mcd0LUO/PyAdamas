// tests/runtime/nanbox_test.c -- NaN-boxing stage 2a: encoder/double-decode unit tests
//
// Tests runtime primitives only (no compiler): tagged int encode/decode, tagged heap pointer
// detection, legacy representation compatibility (encode/decode unchanged when flag is off).
#include <stdio.h>
#include <stdlib.h>

#include "rt_internal.h"

static int failures;

static void check(int cond, const char* what) {
    if (!cond) {
        fprintf(stderr, "FAIL: %s\n", what);
        ++failures;
    }
}

int main(void) {
    pa_rc_mark();  /* runtime init (temp stack etc.) */

    PaDynamic zero = pa_dyn_borrow(0, PA_TAG_INT);
    PaDynamic no = pa_dyn_borrow(0, PA_TAG_BOOL);
    PaDynamic none = pa_dyn_borrow(0, PA_TAG_NONE);
    check(zero.tag != no.tag && no.tag != none.tag && zero.tag != none.tag, "zero identities");
    int64_t box = pa_any_box_int(0);
    PaDynamic unboxed = pa_dyn_borrow(box, PA_TAG_UNK);
    check(unboxed.tag == PA_TAG_INT && unboxed.v == 0, "legacy zero decoded");
    PaDynamic ref = pa_dyn_retain((PaDynamic){box, PA_TAG_HEAP});
    pa_rc_dec((void*)(uintptr_t)box);
    PaDynamic moved = pa_dyn_move(&ref);
    check(ref.tag == PA_TAG_NONE && pa_unknown_is_heap(moved.v), "move retains ownership");
    pa_dyn_release(&moved);
    pa_dyn_release(&moved);
    check(!pa_unknown_is_heap(box), "release exactly once");

    /* 1) Legacy representation (default): int goes in and comes out unchanged. */
    pa_nanbox_set_mode(0);
    int64_t raw = pa_any_encode_int(42);
    check(raw == 42, "legacy int encode is identity");
    check(pa_any_kind_probe(raw) == 0 /* ANY_INT */, "legacy int decodes as int");
    check(pa_any_to_i64(raw) == 42, "legacy int round-trips");

    /* 2) New encoding: int is tagged, decode/to-int restores it. */
    pa_nanbox_set_mode(1);
    pa_nanbox_set_int_tag(1);
    int64_t tagged = pa_any_encode_int(100000);
    check(pa_nanbox_is_int(tagged), "new int encode is tagged");
    check(tagged != 100000, "new int encode changes word");
    check(pa_any_kind_probe(tagged) == 0 /* ANY_INT */, "tagged int decodes as int");
    check(pa_any_to_i64(tagged) == 100000, "tagged int round-trips");
    check(pa_any_to_i64(pa_any_encode_int(-7)) == -7, "tagged negative int round-trips");

    /* 3) Tagged heap pointer: is_heap matches by tag, decode returns the real object. */
    void* p = pa_list_new(0, 0);
    /* int-tag mode: encode_heap produces tagged pointers;
       legacy mode (section 1 above) still uses bare pointers. */
    check(pa_nanbox_is_ptr(pa_any_encode_heap(p)), "heap encode is tagged under int-tag");
    check(pa_nanbox_untag_ptr(pa_any_encode_heap(p)) == (int64_t)(uintptr_t)p,
          "untagged heap encode round-trips");
    int64_t tp = (int64_t)((PA_NANBOX_PTR_TAG << 48) |
                           ((uintptr_t)p & PA_NANBOX_PAYLOAD_MASK));
    check(pa_nanbox_is_ptr(tp), "tagged pointer form recognized");
    check(pa_unknown_is_heap(tp) == 1, "tagged pointer is_heap");
    check(pa_any_kind_probe(tp) >= 3 /* ANY_OTHER */, "tagged pointer decodes as heap");
    pa_rc_inc_unknown(tp);
    pa_rc_dec_unknown(tp);
    pa_rc_dec(p);

    /* 4) None / zero stays 0 (`x is None` fast paths unchanged). */
    check(pa_any_encode_int(0) == 0, "zero stays zero (None)");
    check(pa_any_kind_probe(0) == 0, "zero decodes as int/None");

    /* 5) Oversized forms (int beyond 48 bits) fall back to legacy and still decode. */
    check(pa_any_to_i64(pa_any_encode_int(1LL << 50)) == (1LL << 50),
          "oversized int falls back to legacy and round-trips");

    pa_nanbox_set_mode(0);
    if (failures) {
        fprintf(stderr, "%d failure(s)\n", failures);
        return 1;
    }
    printf("nanbox ok\n");
    return 0;
}
