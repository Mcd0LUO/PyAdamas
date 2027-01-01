/* String construction, conversion, formatting and output. */
#pragma once
#include "rt_api_layout.h"

PyAdamasStr* pa_fmt_i64(int64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_u64(uint64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_bool(int64_t v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_f64(double v, PyAdamasStr* spec);
PyAdamasStr* pa_fmt_str(PyAdamasStr* v, PyAdamasStr* spec);
PyAdamasStr* pa_percent_format(PyAdamasStr* pat, PyAdamasList* args, PyAdamasStr* desc, int64_t is_bytes);
PyAdamasStr* pa_fmt_complex(PyAdamasComplex* v, PyAdamasStr* spec);
PyAdamasStr* pa_repr_str(PyAdamasStr* v);

PyAdamasStr* str_alloc_raw(int64_t len);
/* SSO string fast-path mode flag (initialized in pa_str_fast_mode_init). */
extern int pa_str_sso_fast;

PyAdamasStr* str_seal(PyAdamasStr* s);
PyAdamasStr* str_seal_n(PyAdamasStr* s, int64_t pub);
PyAdamasStr* str_new(const char* p, int64_t len);
PyAdamasStr* str_alloc_raw_cap(int64_t len, int64_t cap);
void pa_str_iadd_slot(PyAdamasStr** slot, PyAdamasStr* b);
PyAdamasStr* str_new_bytes(const char* p, int64_t len);
PyAdamasStr* str_new_ascii(const char* p, int64_t len);
int64_t str_count_cp(const char* p, int64_t n);
int str_seq_len(unsigned char b);
int64_t str_prev_cp(const PyAdamasStr* s, int64_t off);
int64_t str_cp_to_byte(const PyAdamasStr* s, int64_t cp);
uint32_t str_cp_at(const PyAdamasStr* s, int64_t off, int* plen);
int str_cp_bytes(uint32_t cp);
int str_cp_encode(uint32_t cp, char* out);
/* Sequential codepoint lookup using cursor (last cp index, next byte offset). */
PyAdamasStr* pa_str_char_at_cursor(PyAdamasStr* s, int64_t i, PyAdamasStrCursor* cur);
/* Copy C char* to PyAdamasStr; _opt maps NULL to NULL instead of "". */
PyAdamasStr* pa_str_from_cstr(const char* p);
PyAdamasStr* pa_str_from_cstr_opt(const char* p);

void format_double(char* buf, size_t n, double v);
PyAdamasStr* pa_str_concat(PyAdamasStr* a, PyAdamasStr* b);
PyAdamasStr* pa_repr_tuple(PyAdamasList* t, int64_t kind);
PyAdamasStr* pa_repr_any(int64_t v);
PyAdamasStr* pa_repr_set(void* s);
PyAdamasStr* pa_repr_bytes(void* s);
PyAdamasStr* pa_repr_dict_any(PyAdamasDict* d);
PyAdamasStr* pa_str_char_at(PyAdamasStr* s, int64_t i);
PyAdamasStr* pa_str_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step);
PyAdamasStr* pa_bytes_slice(PyAdamasStr* src, int64_t start, int64_t stop, int64_t step);
PyAdamasStr* pa_bytes_concat(PyAdamasStr* a, PyAdamasStr* b);
PyAdamasStr* pa_bytes_repeat(PyAdamasStr* s, int64_t n);
int64_t pa_len_bytes(PyAdamasStr* s);

PyAdamasStr* pa_str_encode(PyAdamasStr* s);
PyAdamasStr* pa_bytes_decode(PyAdamasStr* s);
/* NULL encoding/errors means default utf-8/strict; non-NULL must be validated str. */
PyAdamasStr* pa_str_encode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err);
PyAdamasStr* pa_bytes_decode_ex(PyAdamasStr* s, PyAdamasStr* enc, PyAdamasStr* err);
/* Validate encoding/errors arg as str (tc: 1 str, 0 unknown, >=2 other static type). */
PyAdamasStr* pa_codec_arg_str(int64_t v, int64_t tc, int64_t which, int64_t fn_kind);
PyAdamasStr* pa_str_from_i64(int64_t v);
/* Lazy immortal decimal-string cache for |v| < pa_str_int_cache_limit (0 disables). */
extern int64_t pa_str_int_cache_limit;
PyAdamasStr* pa_small_int_str(int64_t v);
/* Format integer into caller buffer without allocation; returns byte count. */
int64_t pa_i64_to_buf(char* dst, int64_t v);
int64_t pa_u64_to_buf(char* dst, uint64_t v);
PyAdamasStr* pa_str_from_u64(uint64_t v);
PyAdamasStr* pa_uint_to_base(uint64_t v, int64_t base);
/* Unknown value: retains and returns str directly; otherwise formats as integer. */
PyAdamasStr* pa_str_any(int64_t v);
PyAdamasStr* pa_str_from_f64(double v);
PyAdamasStr* pa_str_from_bool(int64_t v);
PyAdamasStr* pa_str_from_none(void);
int64_t pa_str_to_i64(PyAdamasStr* s, int64_t base);
double pa_str_to_f64(PyAdamasStr* s);
int64_t pa_ord(PyAdamasStr* s);
PyAdamasStr* pa_chr(int64_t c);
PyAdamasStr* pa_int_to_base(int64_t v, int64_t base);
double pa_round_f64(double x, int64_t ndigits);
int64_t pa_round_i64(int64_t v, int64_t ndigits);
int64_t pa_str_eq(PyAdamasStr* a, PyAdamasStr* b);

int64_t pa_str_cmp(PyAdamasStr* a, PyAdamasStr* b);
/* String method dispatch; op codes match compiler StrOp indices (unused args are 0). */
int64_t pa_str_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);
int64_t pa_bytes_method(PyAdamasStr* s, int64_t op, int64_t a0, int64_t a1, int64_t a2);

int64_t pa_str_contains(PyAdamasStr* hay, PyAdamasStr* needle);

PyAdamasList* pa_str_to_list(PyAdamasStr* s);
PyAdamasStr* pa_str_capwords(PyAdamasStr* s);
/* Immortal interned single-byte strings and "True"/"False"/"None". */
PyAdamasStr* pa_char_str(int64_t c);
/* Exported single-byte ASCII table populated by pa_static_strs_init. */
extern PyAdamasStr* pa_char_tab[256];
PyAdamasStr* pa_cp_str(uint32_t cp);
PyAdamasStr* pa_str_true(void);
PyAdamasStr* pa_str_false(void);
PyAdamasStr* pa_str_none(void);
/* Find pat[0..m) in base[from..n); returns offset or -1. */
PyAdamasStr* pa_bytes_hex(PyAdamasStr* s);
PyAdamasList* pa_str_partition(PyAdamasStr* s, PyAdamasStr* sep, int64_t from_right);
int64_t pa_find_bytes(const char* base, int64_t n, const char* pat, int64_t m,
                        int64_t from);
PyAdamasList* pa_bytes_to_list(PyAdamasStr* s);
PyAdamasStr* pa_bytes_from_list(PyAdamasList* items);
PyAdamasStr* pa_bytes_zeros(int64_t n);
PyAdamasList* pa_str_wrap_list(PyAdamasStr* s);

void pa_print_i64(int64_t v);
void pa_print_u64(uint64_t v);
void pa_print_any(int64_t v);
/* Print dispatch for unknown float box / list / dict. */
void pa_print_cpy_value(int64_t v);

void pa_print_f64(double v);
void pa_print_bool(int64_t v);
void pa_print_str(PyAdamasStr* s);
void pa_print_bytes(PyAdamasStr* s);
int64_t pa_bytes_at(PyAdamasStr* s, int64_t i);
void pa_print_none(void);
void pa_print_sep(void);
void pa_print_flush(void);
void pa_print_end(void);
/* Recursive print mutex for M>1 concurrent mode. */
void pa_print_lock(void);
void pa_print_unlock(void);

PyAdamasStr* pa_str_concat_i64(PyAdamasStr* prefix, int64_t v);
PyAdamasStr* pa_i64_concat_str(int64_t v, PyAdamasStr* suffix);

int64_t pa_interp_conv(int64_t i);
int64_t pa_interp_expr(int64_t i);
int64_t pa_interp_fmt(int64_t i);
int64_t pa_interp_new(int64_t value, int64_t expr, int64_t conv, int64_t fmt);
int64_t pa_interp_value(int64_t i);

int64_t pa_template_interps(int64_t t);
int64_t pa_template_new(int64_t strings, int64_t interps);
int64_t pa_template_repr(int64_t t);
int64_t pa_template_strings(int64_t t);
int64_t pa_template_values(int64_t t);
