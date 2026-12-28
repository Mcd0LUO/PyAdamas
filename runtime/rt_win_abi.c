// Win64 ABI bridge for pa_any_*_t returning 16-byte PaAnyPair ({payload, tag}).
// Microsoft x64 ABI returns 16-byte structs via a hidden RCX out-pointer rather than RAX/RDX.
// Retained only for ABI compatibility with legacy objects; new code passes a caller-stack slot.
#include "rt_api_values.h"

#if defined(_WIN32)

int64_t pa_win_abi_pair[2];   /* [0]=payload, [1]=tag */

void pa_any_arith_t_win(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b,
                        int64_t reuse_ok) {
    PaAnyPair p = pa_any_arith_t(op, a, tag_a, b, tag_b, reuse_ok);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_neg_t_win(int64_t v, int64_t tag, int64_t reuse_ok) {
    PaAnyPair p = pa_any_neg_t(v, tag, reuse_ok);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_big_binary_t_win(int64_t op, int64_t a, int64_t tag_a, int64_t b,
                             int64_t tag_b) {
    PaAnyPair p = pa_any_big_binary_t(op, a, tag_a, b, tag_b);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_any_invert_t_win(int64_t v, int64_t tag) {
    PaAnyPair p = pa_any_invert_t(v, tag);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

void pa_dyn_from_optional_t_win(int64_t v, int64_t tag) {
    PaAnyPair p = pa_dyn_from_optional_t(v, tag);
    pa_win_abi_pair[0] = p.v;
    pa_win_abi_pair[1] = p.tag;
}

#endif
