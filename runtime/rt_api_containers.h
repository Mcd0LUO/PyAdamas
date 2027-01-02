/* Collection operations and private text arenas. */
#pragma once
#include "rt_api_memory.h"

void pa_list_del_index(PyAdamasList* l, int64_t i);

/* Dict/set mutation version counter (+1 on key insert/delete). */
int64_t pa_dict_version(PyAdamasDict* d);

/* Element-type-specialized list membership checks. */
int64_t pa_list_contains_i64(PyAdamasList* l, int64_t v);
int64_t pa_list_contains_f64(PyAdamasList* l, double v);
int64_t pa_list_contains_str(PyAdamasList* l, PyAdamasStr* v);

void list_destroy(void* p);
void list_gc_release(void* p);

/* Grow data buffer to ncap; replaces inline buffers with a heap allocation. */
int64_t* list_buf_grow(PyAdamasList* l, int64_t ncap);
/* elem_kind: 0 non-heap, 1 heap, 2 unknown, 3 empty, 4 raw float. */
PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind);
PyAdamasList* pa_any_as_list(int64_t v);
PyAdamasList* pa_zip_star(PyAdamasList* rows);
PyAdamasList* pa_zip_star_strict(PyAdamasList* rows, int64_t strict);
void pa_rt_selftest(void);
/* Fixed-arity tuple constructor (n <= 4); elem_kind == 0 allocates untracked. */
PyAdamasList* pa_tuple_new_filled(int64_t n, int64_t elem_kind, int64_t a, int64_t b,
                                  int64_t c, int64_t d);
PyAdamasRange* pa_range_new(int64_t start, int64_t stop, int64_t step);
int64_t pa_range_len(PyAdamasRange* r);
int64_t pa_range_first(PyAdamasRange* r);
int64_t pa_range_step(PyAdamasRange* r);
int64_t pa_range_stop(PyAdamasRange* r);
int64_t pa_range_get(PyAdamasRange* r, int64_t i);
int64_t pa_range_contains(PyAdamasRange* r, int64_t v);
int64_t pa_range_eq(PyAdamasRange* a, PyAdamasRange* b);
int64_t pa_range_sum_i64(PyAdamasRange* r, int64_t start);
double pa_range_sum_f64(PyAdamasRange* r, double start);
int64_t pa_range_min_i64(PyAdamasRange* r);
int64_t pa_range_max_i64(PyAdamasRange* r);
int64_t pa_range_any(PyAdamasRange* r);
int64_t pa_range_all(PyAdamasRange* r);
PyAdamasList* pa_range_to_list(PyAdamasRange* r);
PyAdamasStr* pa_range_repr(PyAdamasRange* r);
/* heap: 0 scalar, 1 heap, 2 unknown, 4 float. */
void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap);
extern int pa_strvec_enabled;
/* Common value storage for private collections. A negative word encodes
   tag:1, code points:15, bytes:16, offset:32. A nonnegative word owns a
   normal reference. Borrowed descriptors never leave a proven read. */
typedef struct {
    PyAdamasStr* owner; /* read-only spans retain one immutable source; no trailing NUL guarantee */
    size_t used, live, capacity;
    PyAdamasStr borrowed;
    char bytes[];
} PaTextArena;
PaTextArena* pa_text_reserve(PaTextArena* a, size_t extra);
void pa_text_release(PaTextArena* a);
void pa_text_shutdown(void);
extern int pa_text_span_on, pa_region_on, pa_probe_reuse_on;
static inline int64_t pa_text_word(size_t off, int64_t n, int64_t pub) {
    return (int64_t)((UINT64_C(1)<<63) | ((uint64_t)pub<<48) | ((uint64_t)n<<32) | off);
}
static inline int pa_text_fits(int64_t len, int64_t pub) {
    return (uint64_t)len <= UINT16_MAX && (uint64_t)pub <= INT16_MAX;
}
static inline int pa_text_can_take(const PyAdamasStr* s) {
    if (!s || pa_rc_atomic_enabled) return 0;
    const PyAdamasRc* h = (const PyAdamasRc*)s - 1;
    return (h->rc == 1 || (h->rc == 2 && temp_len && temp_stack[temp_len-1] == s)) &&
           h->kind == PYADAMAS_RC_STR && !pa_str_is_view(h) && pa_text_fits(s->len, s->pub);
}
static inline size_t pa_text_size(int64_t word) {
    return (size_t)(uint16_t)((uint64_t)word >> 32) + 1;
}
static inline int64_t pa_text_store(PaTextArena* a, size_t off, const char* bytes, int64_t n, int64_t pub) {
    if (n) memcpy(a->bytes + off, bytes, (size_t)n);
    a->bytes[off+n] = 0;
    return pa_text_word(off, n, pub);
}
static inline int64_t pa_text_push(PaTextArena* a, const char* bytes, int64_t n, int64_t pub) {
    size_t off = a->used;
    a->used += (size_t)n+1;
    a->live += (size_t)n+1;
    return pa_text_store(a, off, bytes, n, pub);
}
static inline PyAdamasStr* pa_text_read(const PaTextArena* a, int64_t word, PyAdamasStr* scratch) {
    if (word >= 0) return (PyAdamasStr*)(uintptr_t)word;
    *scratch = (PyAdamasStr){.pub=((uint64_t)word>>48)&INT16_MAX,
                           .len=(uint16_t)((uint64_t)word>>32),
                           .data=(a->owner ? a->owner->data : a->bytes)+(uint32_t)word};
    return scratch;
}
void pa_strvec_push_span(PyAdamasList* l, const char* bytes, int64_t n);
PyAdamasStr* pa_strvec_get(PyAdamasList* l, int64_t i);
void pa_strvec_set(PyAdamasList* l, int64_t i, int64_t value);
void pa_strvec_append(PyAdamasList* l, int64_t value, int64_t kind);
/* String builder runtime side: an untracked kind-0 list used as a byte buffer
   (len = bytes written, cap = slot capacity so byte cap = cap*8, bits_cap = codepoints).
   Only pa_sb_append and finalizing StrMethod op 45 touch it. */
void pa_sb_append(PyAdamasList* sb, PyAdamasStr* s, int64_t unused);
/* Convert builder bytes into a str and consume sb ownership. */
int64_t pa_sb_finish(PyAdamasList* sb);
/* Builder variant tracking pub as (codepoints - bytes); must pair append2 with finish2. */
void pa_sb_append2(PyAdamasList* sb, PyAdamasStr* s, int64_t unused);
int64_t pa_sb_finish2(PyAdamasList* sb);
/* Batch append of src[lo:hi] into dst; heap is source element kind (0/1/2/4). */
PyAdamasList* pa_list_self_suffix(PyAdamasList* l, int64_t lo, int64_t hi);
void pa_list_copy_range(PyAdamasList* dst, PyAdamasList* src, int64_t lo, int64_t hi,
                        int64_t heap);
/* Try reusing uniquely owned (rc == 1) kind-0 list old for src[lo:hi] instead of allocating;
   returns 0 if any safety/capacity/aliasing check fails. */
int64_t pa_list_slice_reuse_do(PyAdamasList* old, PyAdamasList* src, int64_t lo,
                               int64_t hi, int64_t heap);
/* Specialize empty list before first write; owned != 0 transfers ownership without retain. */
void pa_list_prep(PyAdamasList* l, int64_t v, int64_t vk, int64_t owned);
int64_t pa_list_get(PyAdamasList* l, int64_t i);
int64_t pa_tuple_dynamic_get(PyAdamasList* t, int64_t i, PyAdamasStr* tags);
/* heap is the static kind of v (0/1/2). Only heap == 2 probes via pa_unknown_is_heap
   so large integer/float bit patterns are never mistaken for heap addresses. */
void pa_list_set(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
/* Maintain elem_kind/heap_bits on index writes without retain/release; tracks untracked lists on upgrade. */
void pa_list_store_kind(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
/* Drop kind-2 bitmap when layout-shifting ops cannot maintain bits per index. */
void pa_list_drop_bits(PyAdamasList* l);
void pa_list_set_len(PyAdamasList* l, int64_t n);
void pa_list_extend(PyAdamasList* dst, PyAdamasList* src);
/* In-place list repetition (`l *= n`); n <= 0 clears. */
void pa_list_inplace_repeat(PyAdamasList* l, int64_t n);
PyAdamasList* pa_list_copy(PyAdamasList* src);
PyAdamasList* pa_list_repeat(PyAdamasList* src, int64_t n);
PyAdamasStr* pa_str_repeat(PyAdamasStr* s, int64_t n);
PyAdamasStr* pa_sha256_digest(PyAdamasStr* data);
PyAdamasStr* pa_sha256_hex(PyAdamasStr* data);
PyAdamasStr* pa_b64encode(PyAdamasStr* data, int64_t urlsafe);
PyAdamasStr* pa_b64decode(PyAdamasStr* data);
PyAdamasList* pa_list_reversed(PyAdamasList* src);
/* Kind 4 uses the lexicographic descriptor. A complemented kind requests stable descending order. */
void pa_list_sort(PyAdamasList* l, int64_t kind, PyAdamasStr* desc);
PyAdamasList* pa_sorted_list(PyAdamasList* src, int64_t kind, PyAdamasStr* desc);
int64_t pa_list_index(PyAdamasList* l, int64_t v, int64_t kind, int64_t start, int64_t stop);
int64_t pa_list_count(PyAdamasList* l, int64_t v, int64_t kind);
/* heap matches pa_list_set static kind semantics. */
void pa_list_insert(PyAdamasList* l, int64_t i, int64_t v, int64_t heap);
void pa_list_reverse(PyAdamasList* l);
int64_t pa_int_bit_length(int64_t v);
int64_t pa_int_bit_count(int64_t v);
PyAdamasList* pa_enumerate_list_start(PyAdamasList* seq, int64_t start);
PyAdamasList* pa_enumerate_list(PyAdamasList* seq);
PyAdamasList* pa_zipn_list(PyAdamasList* rows);
PyAdamasList* pa_zipn_list_strict(PyAdamasList* rows, int64_t strict);
PyAdamasList* pa_zip2_list(PyAdamasList* a, PyAdamasList* b);
PyAdamasList* pa_zip2_list_strict(PyAdamasList* a, PyAdamasList* b, int64_t strict);
PyAdamasDict* pa_dict_from_pairs(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                              int64_t val_own, int64_t hash_slot, int64_t eq_slot);
PyAdamasDict* pa_set_from_list(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                             int64_t hash_slot, int64_t eq_slot);
int64_t pa_list_sum_i64(PyAdamasList* l, int64_t start);
double pa_list_sum_f64(PyAdamasList* l, double start);
int64_t pa_list_min_i64(PyAdamasList* l);
int64_t pa_list_max_i64(PyAdamasList* l);
uint64_t mix64(uint64_t x);
/* FNV-1a + mix64 string hash (shared by dict lookup and optional concat precomputation). */
static inline int64_t pa_str_hash_final(uint64_t h) {
    h = mix64(h);
    return (int64_t)(h ? h : 1);
}
static inline int64_t pa_str_hash_bytes(const char* d, int64_t n) {
    uint64_t h = 1469598103934665603ull;
    for (int64_t i = 0; i < n; ++i) {
        h ^= (unsigned char)d[i];
        h *= 1099511628211ull;
    }
    return pa_str_hash_final(h);
}
/* Toggle for concat chash precomputation (PYADAMAS_STR_HASH_FUSE=1 enables). */
extern int pa_env_str_fused;

/* Runtime string/list fast-path toggles (env =0 disables). */
extern int pa_rt_join_flat;
extern int pa_rt_list_grow32;
extern int pa_rt_list_grow64;
extern int pa_rt_dec_imm4;
int64_t dict_hash_value(int64_t kind, int64_t v);
int dict_key_eq(int64_t kind, int64_t a, int64_t b);
void dict_destroy(void* p);
void dict_gc_release(void* p);
PyAdamasDict* pa_dict_new(int64_t key_kind, int64_t key_own, int64_t val_own,
                        int64_t hash_slot, int64_t eq_slot);
void pa_dict_mark_flags(void* v, int64_t bits);
void pa_dict_reserve(PyAdamasDict* d, int64_t n);
void pa_dict_set(PyAdamasDict* d, int64_t key, int64_t val);
int64_t pa_dict_get(PyAdamasDict* d, int64_t key);
void pa_dict_set_default_factory(PyAdamasDict* d, int64_t factory);
/* Fused contains+get: returns 1 and writes borrowed value to *out if found, else 0. */
int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out);
int64_t pa_dict_contains(PyAdamasDict* d, int64_t key);
int64_t pa_dict_contains_numeric(PyAdamasDict* d, int64_t key);
int64_t pa_dict_get_numeric(PyAdamasDict* d, int64_t key);
int64_t pa_dict_get_opt_numeric(PyAdamasDict* d, int64_t key);
int64_t pa_dict_get_or_numeric(PyAdamasDict* d, int64_t key, int64_t def);
int64_t pa_dict_get_scalar_numeric(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box);
/* Specialized dict[str, scalar]/set[str] fast entries (PYADAMAS_INLINE_STRDICT=0 disables);
   non-str domains, class keys, and incremental mark fall back to generic pa_dict_*. */
int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key);
void pa_dict_set_str(PyAdamasDict* d, int64_t key, int64_t val);
int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key);
int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out);
int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def);
int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key);
void pa_dict_bump_str(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta);
void pa_dict_bump_bytes_range(PyAdamasDict* d, PyAdamasStr* s, int64_t lo, int64_t hi, int64_t def, int64_t delta);
/* Fused d[k] = d.get(k, def) + delta helper (defined in rt_dict.c). */
void pa_dict_bump(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta);
int64_t pa_dict_key_at(PyAdamasDict* d, int64_t i);
int64_t pa_dict_val_at(PyAdamasDict* d, int64_t i);
int64_t pa_dict_get_or(PyAdamasDict* d, int64_t key, int64_t def);
int64_t pa_dict_get_opt(PyAdamasDict* d, int64_t key);
int64_t pa_dict_get_scalar(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box);
int own_to_list_kind(int64_t own);
PyAdamasList* pa_dict_keys(PyAdamasDict* d);
PyAdamasList* pa_dict_values(PyAdamasDict* d);
PyAdamasList* pa_dict_items(PyAdamasDict* d);
int64_t pa_dict_eq(PyAdamasDict* a, PyAdamasDict* b, PyAdamasStr* chain);
int64_t chain_set_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                     int64_t depth);
int64_t pa_set_eq(PyAdamasDict* a, PyAdamasDict* b);
int64_t pa_set_cmp(PyAdamasDict* a, PyAdamasDict* b, int64_t op);
void pa_dict_update(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_f64(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_i2f(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_none(PyAdamasDict* dst, PyAdamasDict* src);
void pa_dict_update_bool(PyAdamasDict* dst, PyAdamasDict* src);
/* In-place set operations (sets share PyAdamasDict). */
void pa_set_convert_keys(PyAdamasDict* dst, PyAdamasDict* src, int64_t flags);
void pa_set_check_keys(PyAdamasDict* set, int64_t code);
void pa_set_intersect_update(PyAdamasDict* s, PyAdamasDict* t);
void pa_set_difference_update(PyAdamasDict* s, PyAdamasDict* t);
PyAdamasDict* pa_set_union(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_intersection(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_difference(PyAdamasDict* a, PyAdamasDict* b);
PyAdamasDict* pa_set_symdiff(PyAdamasDict* a, PyAdamasDict* b);
void pa_set_symdiff_update(PyAdamasDict* s, PyAdamasDict* t);
PyAdamasDict* pa_dict_copy(PyAdamasDict* src);

void dict_rebuild(PyAdamasDict* d);
int dict_take(PyAdamasDict* d, int64_t key, int64_t* val_out);
int64_t pa_dict_pop(PyAdamasDict* d, int64_t key, int64_t has_default, int64_t def);
int64_t pa_dict_pop_dynamic(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box);
PyAdamasList* pa_dict_popitem(PyAdamasDict* d);
int64_t pa_dict_pop_last(PyAdamasDict* d);
void pa_dict_remove(PyAdamasDict* d, int64_t key, int64_t missing_ok);
void pa_dict_clear(PyAdamasDict* d);
int list_value_eq(int64_t kind, int64_t a, int64_t b);
/* Recursive element equality chain generated from static types (see rt_list_compare.c). */
int chain_elem_eq(int kind, int64_t x, int64_t y, const uint8_t* chain, int64_t len,
                  int64_t depth);
int64_t chain_list_eq(PyAdamasList* a, PyAdamasList* b, const uint8_t* chain, int64_t len,
                      int64_t depth);
int64_t chain_dict_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                      int64_t depth);
int64_t pa_list_contains(PyAdamasList* l, int64_t v, int64_t kind);
int64_t pa_minmax_by_keys(PyAdamasList* seq, PyAdamasList* keys, int64_t kind,
                          PyAdamasStr* desc, int64_t want_max);
PyAdamasList* pa_list_sorted_by(PyAdamasList* src, PyAdamasList* keys, int64_t kind,
                                PyAdamasStr* desc);
void pa_list_sort_by_inplace(PyAdamasList* dst, PyAdamasList* keys, int64_t kind,
                             PyAdamasStr* desc);
int64_t pa_list_eq(PyAdamasList* a, PyAdamasList* b, PyAdamasStr* chain);

void slice_bounds(int64_t len, int64_t start, int64_t stop, int64_t step, int64_t* out_start, int64_t* out_stop, int64_t* out_step);
int64_t slice_total(int64_t start, int64_t stop, int64_t step);
PyAdamasList* pa_list_slice(PyAdamasList* src, int64_t start, int64_t stop, int64_t step);
void pa_list_slice_assign(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step, PyAdamasList* src);
void pa_list_slice_del(PyAdamasList* dst, int64_t start, int64_t stop, int64_t step);

PyAdamasStr* pa_strvec_snapshot(PyAdamasList* l, int64_t i);

int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k);
int64_t pa_strmap_get(PyAdamasDict* d, int64_t k);
int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback);
int64_t pa_strvec_split(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);
int64_t pa_strvec_split_read(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);

void pa_list_fill(PyAdamasList* l, int64_t v, int64_t n, int64_t heap);
void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta);
void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v);

void pa_heapq_push(PyAdamasList* l, int64_t item);
int64_t pa_heapq_pop(PyAdamasList* l);
void pa_heapq_push_max(PyAdamasList* l, int64_t item);
int64_t pa_heapq_pop_max(PyAdamasList* l);
void pa_heapq_heapify(PyAdamasList* l);
void pa_heapq_heapify_max(PyAdamasList* l);
int64_t pa_heapq_pushpop(PyAdamasList* l, int64_t item);
int64_t pa_heapq_replace(PyAdamasList* l, int64_t item);
int64_t pa_heapq_pushpop_max(PyAdamasList* l, int64_t item);
int64_t pa_heapq_replace_max(PyAdamasList* l, int64_t item);
int64_t pa_bisect_left(PyAdamasList* l, int64_t x, int64_t lo, int64_t hi);
int64_t pa_bisect_right(PyAdamasList* l, int64_t x, int64_t lo, int64_t hi);
