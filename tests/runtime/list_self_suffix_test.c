// Path coverage test for pa_list_self_suffix (hot / handoff / pool full / bounds).
//
// Compile-time lower/list_suffix.cpp only emits pa_list_self_suffix for IR shapes that shrink
// a uniquely-owned list suffix in place; ordinary pa source rarely constructs the trigger
// where the prefix contains non-ITUPLE elements -- that handoff cold path has no real test
// coverage in the suite, so test the runtime function directly:
//   1) hot path: kind1 list + clean ITUPLE elements + lo=1..4 (hi==len);
//   2) handoff: prefix mixes in str (rc==1 but kind/marked not LIST|ITUPLE),
//      each element goes back to pa_rc_dec_slow; moving/shrinking the suffix must match the slow path;
//   3) pool full: first release >512 ITUPLEs to fill the dedicated pool; hot path's whole-range
//      capacity check must fall back to the cold path;
//   4) bounds: empty list / lo==hi / invalid range (original semantics: clear, no crash or OOB read).
#include <stdlib.h>
#include <stdint.h>
#include <stdio.h>

#include "rt_internal.h"

/* Normal Release builds pass -DNDEBUG to test TUs (assert is compiled out), so use a
   CHECK that always applies: a failed assertion must turn ctest red. */
#define CHECK(cond)                                                       \
    do {                                                                  \
        if (!(cond)) {                                                    \
            fprintf(stderr, "CHECK FAILED %s:%d: %s\n", __FILE__, __LINE__, \
                    #cond);                                               \
            abort();                                                      \
        }                                                                 \
    } while (0)

static void* roots[2];

static PyAdamasList* make_int_tuple_list(int n) {
    PyAdamasList* l = pa_list_new(0, 1);
    for (int i = 0; i < n; ++i) {
        PyAdamasList* t = pa_tuple_new_filled(2, 0, 100 + i, 200 + i, 0, 0);
        pa_list_append(l, (int64_t)(uintptr_t)t, 1);
    }
    return l;
}

static void check_int_tuple_list(const PyAdamasList* l, int lo, int n) {
    CHECK(l->len == n - lo);
    for (int64_t k = 0; k < l->len; ++k) {
        const PyAdamasList* t = (const PyAdamasList*)(uintptr_t)l->data[k];
        CHECK(t->data[0] == 100 + lo + k && t->data[1] == 200 + lo + k);
    }
}

int main(void) {
    void* sp = __builtin_frame_address(0);
    pa_gc_init(roots, 0, sp);
    pa_rc_stats_init();
    pa_disable_unknown_index();

    /* 1) hot path: lo=1..4 (queue-advance shape with hi==len). */
    for (int lo = 1; lo <= 4; ++lo) {
        PyAdamasList* l = make_int_tuple_list(6);
        const int n = 6;
        pa_list_self_suffix(l, lo, n);
        check_int_tuple_list(l, lo, n);
        pa_rc_dec(l);
    }

    /* 2) handoff cold path: prefix mixes in str elements (shape mismatch, each element goes back to the slow path). */
    for (int lo = 1; lo <= 4; ++lo) {
        PyAdamasList* l = pa_list_new(0, 1);
        for (int i = 0; i < 6; ++i) {
            if (i % 2 == 0) {
                pa_list_append(l, (int64_t)(uintptr_t)pa_str_from_cstr("s"), 1);
            } else {
                PyAdamasList* t = pa_tuple_new_filled(2, 0, 10 + i, 20 + i, 0, 0);
                pa_list_append(l, (int64_t)(uintptr_t)t, 1);
            }
        }
        pa_list_self_suffix(l, lo, 6);
        CHECK(l->len == 6 - lo);
        pa_rc_dec(l);
    }

    /* 3) pool full: release 600 clean ITUPLEs to fill the dedicated pool; hot path must fall back entirely. */
    {
        PyAdamasList* big = make_int_tuple_list(600);
        pa_rc_dec(big);
        PyAdamasList* l = make_int_tuple_list(6);
        pa_list_self_suffix(l, 4, 6);
        check_int_tuple_list(l, 4, 6);
        pa_rc_dec(l);
    }

    /* 4) bounds: empty list, lo==hi, invalid range. */
    {
        PyAdamasList* l = pa_list_new(0, 1);
        pa_list_self_suffix(l, 0, 0);
        CHECK(l->len == 0);
        pa_list_self_suffix(l, 3, 2);
        CHECK(l->len == 0);
        pa_rc_dec(l);
    }

    printf("list_self_suffix_test: ALL OK\n");
    return 0;
}
