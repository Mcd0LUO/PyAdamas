/* Numeric, dynamic value and class protocols. */
#pragma once
#include "rt_api_layout.h"

PyAdamasBig* pa_big_from_i64(int64_t v);
PyAdamasBig* pa_big_from_u64(uint64_t v);
PyAdamasBig* pa_big_from_f64(double d);          /* int(float): truncate toward zero. */
PyAdamasBig* pa_big_from_cstr(const char* s, int64_t base);
PyAdamasBig* pa_big_from_str(PyAdamasStr* s, int64_t base);
int64_t pa_big_to_i64(PyAdamasBig* a);           /* Wrapping low-64-bit cast. */
double pa_big_to_f64(PyAdamasBig* a);            /* Correctly rounded; OverflowError if out of range. */
PyAdamasBig* pa_big_add(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_sub(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_mul(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_floordiv(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_mod(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_pow(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_round(PyAdamasBig* a, int64_t ndigits);
PyAdamasBig* pa_big_pow_mod(PyAdamasBig* base, PyAdamasBig* exp, PyAdamasBig* mod);
int64_t pa_big_cmp(PyAdamasBig* a, PyAdamasBig* b);   /* -1/0/1 */
/* Only -1, 0 and 1 denote ordered outcomes. */
enum { PA_NUM_UNORDERED = -2, PA_NUM_NONNUMERIC = -3 };
int64_t pa_num_cmp_i64_f64(int64_t i, double d);
int pa_num_cmp_words(int64_t a, int ka, int64_t b, int kb);
int pa_big_cmp_i64(const PyAdamasBig* a, int64_t b);
int pa_num_probe_key(int64_t word, int64_t kind, int64_t* key);
int pa_big_exact_f64(PyAdamasBig* a, double* out);
int64_t pa_big_cmp_f64(PyAdamasBig* a, double d);
int64_t pa_big_eq(PyAdamasBig* a, PyAdamasBig* b);
int64_t pa_big_truth(PyAdamasBig* a);
PyAdamasBig* pa_big_neg(PyAdamasBig* a);
PyAdamasBig* pa_big_abs(PyAdamasBig* a);
PyAdamasBig* pa_big_not(PyAdamasBig* a);          /* ~a = -a-1 */
double pa_big_truediv(PyAdamasBig* a, PyAdamasBig* b);  /* Correctly rounded double. */
PyAdamasBig* pa_big_and(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_or(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_xor(PyAdamasBig* a, PyAdamasBig* b);
PyAdamasBig* pa_big_lshift(PyAdamasBig* a, PyAdamasBig* cnt);
PyAdamasBig* pa_big_rshift(PyAdamasBig* a, PyAdamasBig* cnt);
PyAdamasStr* pa_big_str(PyAdamasBig* a);         /* Decimal string (matches repr). */
PyAdamasStr* pa_big_to_base(PyAdamasBig* a, int64_t base);  /* 2/8/10/16 */
PyAdamasStr* pa_big_fmt(PyAdamasBig* a, PyAdamasStr* spec); /* format() helper (rt_format.c). */

PyAdamasComplex* pa_complex_new(double re, double im);
PyAdamasComplex* pa_complex_add(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_sub(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_mul(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_div(PyAdamasComplex* a, PyAdamasComplex* b);
PyAdamasComplex* pa_complex_neg(PyAdamasComplex* a);
double pa_complex_abs(PyAdamasComplex* a);
double pa_complex_real(PyAdamasComplex* a);
double pa_complex_imag(PyAdamasComplex* a);
PyAdamasComplex* pa_complex_conj(PyAdamasComplex* a);
PyAdamasStr* pa_complex_str(PyAdamasComplex* a);
int64_t pa_complex_eq(PyAdamasComplex* a, PyAdamasComplex* b);
int64_t pa_complex_truth(PyAdamasComplex* a);
int64_t pa_truth_unknown(int64_t v);
/* Dynamic unknown-value boxing/arithmetic helpers (rt_any.c). */
int64_t pa_any_from_f64(double v);
/* Indirect-call float ABI: pa_dyn_boxret requests boxed float return;
   pa_dyn_unbox_f64 accepts either raw double bits or a CPYFLOAT box. */
extern PA_MT_TLS int64_t pa_dyn_boxret;
extern PA_MT_TLS int64_t pa_dyn_argbox;
extern PA_MT_TLS int64_t pa_dyn_ret_f64;
double pa_dyn_unbox_f64(int64_t w);
int64_t pa_any_is_float(int64_t v);
int64_t pa_any_box_int(int64_t v);
int pa_any_int_box_value(int64_t v, int64_t* out);
int pa_any_intlike_box_value(int64_t v, int64_t* out);
void pa_any_float_cache_shutdown(void);
double pa_any_to_f64(int64_t v);
int64_t pa_any_to_i64(int64_t v);
int64_t pa_any_index_i64(int64_t v);
int64_t pa_any_arith(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);
int64_t pa_any_neg(int64_t v, int64_t dv);
int64_t pa_any_big_binary(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);
int64_t pa_any_invert(int64_t v, int64_t dv);
int64_t pa_any_cmp(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db);

PaDynamic pa_dyn_borrow(int64_t v, int64_t tag);
PaDynamic pa_dyn_retain(PaDynamic value);
PaDynamic pa_dyn_move(PaDynamic* slot);
void pa_dyn_release(PaDynamic* slot);
int64_t pa_any_load_tag(int64_t v);
PyAdamasBig* pa_any_to_big(int64_t v);
PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok);
PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok);
PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b);
PaAnyPair pa_any_invert_t(int64_t v, int64_t tag);
int64_t pa_any_cmp_t(int64_t op, int64_t a, int64_t tag_a,
                     int64_t b, int64_t tag_b);
int64_t pa_any_is_float_t(int64_t v, int64_t tag);
double pa_any_to_f64_t(int64_t v, int64_t tag);
int64_t pa_any_to_i64_t(int64_t v, int64_t tag);
void pa_print_any_repr(int64_t v);
/* Runtime type codes, isinstance predicates, and tag-aware repr helpers.
   Falls back to object header kind when the tag carries no concrete type. */
int64_t pa_any_type(int64_t v, int64_t tag);
int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code);
PyAdamasStr* pa_repr_any_t(int64_t v, int64_t tag);
void pa_print_any_repr_t(int64_t v, int64_t tag);

/* Unknown-domain stats (PYADAMAS_ANY_STATS=1). */
extern int pa_any_stats_on;
extern int64_t pa_stat_any_from_f64;
extern int64_t pa_stat_any_from_f64_hit;
extern int64_t pa_stat_any_from_f64_alloc;
extern int64_t pa_stat_unknown_is_heap;
extern int64_t pa_stat_any_heap_legacy;
extern int64_t pa_stat_any_small_int;
extern int64_t pa_stat_any_raw_word;
extern int64_t pa_stat_any_raw_double_like;
extern int64_t pa_stat_any_tagged;
extern int pa_nanbox_check_on;
/* NaN-boxing mode switches (PYADAMAS_NANBOX=1, default off). */
extern int pa_nanbox_on;
extern int pa_nanbox_int_tag;
extern int pa_nanbox_imm;
void pa_nanbox_set_mode(int on);
void pa_nanbox_set_int_tag(int on);
int64_t pa_any_kind_probe(int64_t v);
#define PA_NANBOX_PTR_TAG 0xFFF8ULL
#define PA_NANBOX_INT_TAG 0xFFF9ULL
#define PA_NANBOX_IMM_TAG 0xFFFAULL
#define PA_NANBOX_PAYLOAD_MASK 0xFFFFFFFFFFFFULL
/* Immediates for int-tag mode (None/False/True): 0xFFFA | payload. */
#define PA_NANBOX_NONE_WORD  0xFFFA000000000000LL
#define PA_NANBOX_FALSE_WORD 0xFFFA000000000001LL
#define PA_NANBOX_TRUE_WORD  0xFFFA000000000002LL
static inline int pa_nanbox_is_imm(int64_t v) {
    return ((uint64_t)v >> 48) == PA_NANBOX_IMM_TAG;
}
static inline int64_t pa_nanbox_imm_payload(int64_t v) {
    return (int64_t)((uint64_t)v & PA_NANBOX_PAYLOAD_MASK);
}
static inline int pa_nanbox_is_ptr(int64_t v) {
    /* Default mode stores raw IEEE-754 doubles; negative quiet NaN
       (0xFFF8000000000000, e.g. 0.0 / 0.0 on x86-64) shares the PTR tag bits. */
    return (pa_nanbox_on || pa_nanbox_int_tag) &&
           ((uint64_t)v >> 48) == PA_NANBOX_PTR_TAG;
}
static inline int pa_nanbox_is_int(int64_t v) {
    return (pa_nanbox_on || pa_nanbox_int_tag) &&
           ((uint64_t)v >> 48) == PA_NANBOX_INT_TAG;
}
static inline int64_t pa_nanbox_untag_ptr(int64_t v) {
    return (int64_t)((uint64_t)v & PA_NANBOX_PAYLOAD_MASK);
}
static inline int64_t pa_nanbox_untag_int(int64_t v) {
    uint64_t u = (uint64_t)v & PA_NANBOX_PAYLOAD_MASK;
    if (u & (1ULL << 47)) u |= 0xFFFF000000000000ULL;  /* 48-bit sign extension */
    return (int64_t)u;
}
/* Single entry points for unknown-value encoding/decoding. */
int64_t pa_any_encode_int(int64_t v);
int64_t pa_nanbox_untag_value(int64_t v);
int64_t pa_nanbox_encode_none(int64_t unused);
int64_t pa_nanbox_encode_bool(int64_t b);
int64_t pa_any_is_none(int64_t v);
/* Canonical unknown-domain scalars: None/bool use unique immortal JSONNULL/JSONBOOL boxes;
   ints (including 0/1) remain raw machine words. */
int64_t pa_dyn_none(void);
int64_t pa_dyn_bool(int64_t b);
int64_t pa_dyn_is_bool(int64_t v, int64_t want);
/* Conversions between pointer/FFI Optional[T] (0 = None) and unknown domain (None box). */
int64_t pa_dyn_from_optional(int64_t v);
int64_t pa_dyn_to_optional(int64_t v);
int64_t pa_dyn_box_optional(int64_t v, int64_t want_bool);
int64_t pa_dyn_to_optional_scalar(int64_t v, int64_t want_bool);
double pa_dyn_to_optional_f64(int64_t v);
int64_t pa_dyn_to_optional_str(int64_t v);
int64_t pa_dyn_optional_container_guard(
    int64_t container, int64_t is_dict,
    int64_t check_keys, int64_t check_values);
int64_t pa_any_is_str(int64_t v);
PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag);
int64_t pa_nanbox_int_lenient(int64_t v);
int64_t pa_any_encode_f64(double v);
int64_t pa_any_encode_heap(void* p);
int64_t pa_nanbox_tagged_ptr(void* p);
void* pa_nanbox_untag_ptr_raw(int64_t w);
extern int64_t pa_stat_any_to_f64;
void pa_any_stats_dump(void);
/* NaN-box print/str prep: returns 0 if already printed; otherwise returns untagged heap ptr. */
int64_t pa_nanbox_print_prep(int64_t v);
void pa_any_stats_init(void);

int64_t pa_isinstance(void* obj, int64_t class_id);
/* Runtime type checks for Any -> annotated assignments (throws TypeError on mismatch).
   kind: 1 instance(cid), 2 list[instance(cid)], 3 non-heap list, 4 heap list, 5 any list. */
void pa_dyn_check(void* v, int64_t kind, int64_t cid);
void pa_dyn_check_dict(void* v, int64_t kk, int64_t kc, int64_t vk, int64_t vc);
void pa_dyn_check_nested(void* v, PyAdamasStr* desc);
void pa_dyn_list_arg_check(PyAdamasList* l, int64_t want);
int64_t pa_obj_class_id(void* obj);
int64_t pa_is_named_class(void* obj, PyAdamasStr* qualname);
/* Integer MRO check using FNV-1a 64 qualname hash (metadata slot 8). */
int64_t pa_is_instance_of(void* obj, int64_t cid);

/* Runtime class object (cid = -1 for cross-module classes; name is owned). */
#define PYADAMAS_CLASS_MAGIC 0x434c415300000001LL
typedef struct {
    int64_t magic;
    int64_t cid;
    int64_t ctor;
    int64_t* vtable;
    PyAdamasStr* name;
} PyAdamasClass;

void* pa_class_new(int64_t cid, int64_t ctor, int64_t* vtable, PyAdamasStr* name);
int64_t pa_class_eq_any(void* a, void* b);
int64_t pa_class_cid(void* cls);
int64_t pa_class_ctor(void* cls);
void* pa_class_method(void* cls, int64_t slot);
/* Dynamic method dispatch table registration (class id -> method name table). */
void pa_dyn_register_meta(const int64_t* tbl);
/* Optional code-address -> positional arity table for dynamic call fallback checks. */
void pa_dyn_register_arity(const int64_t* tbl);
int64_t pa_dyn_lookup_slot(void* obj, const char* name);
void* pa_dyn_lookup(void* obj, const char* name);
int pa_dyn_call_getitem(int64_t obj, int64_t idx, int64_t* out);
int pa_dyn_call_float(int64_t obj, double* out);
int64_t pa_dyn_slot_in_vtable(int64_t* vt, const char* name);
/* Inline-cache lookup using a 2-word .bss cache slot. */
int64_t pa_dyn_slot_cached(int64_t* cache, int64_t* vt, const char* name);
void* pa_dyn_fn_cached(int64_t* cache, int64_t* vt, const char* name);
/* Monomorphic-cached dynamic method resolution; throws TypeError on unsafe signature or arity mismatch. */
/* adapter wraps callable attributes returned on name-table miss to drop self. */
int64_t pa_dyn_resolve_site(int64_t site, void* obj, PyAdamasStr* name, int64_t argc,
                            int64_t adapter);
/* Dynamic method call with keyword args (kwnames separated by 0x1f).
   Only native receivers bind kwargs; user methods raise TypeError. */
int64_t pa_dyn_call_kw(void* obj, PyAdamasStr* name_s, int64_t npos, int64_t nkw,
                       PyAdamasList* vals, PyAdamasStr* kwnames);
/* Dynamic attribute read along MRO chain; raises AttributeError if missing. */
int64_t pa_dyn_get_attr(void* obj, PyAdamasStr* name);
/* Instance dict lookup falling back to __getattr__ slot (_f returns raw double bits). */
int64_t pa_dyn_attr_get(void* obj, PyAdamasStr* name, int64_t slot);
int64_t pa_dyn_attr_get_f(void* obj, PyAdamasStr* name, int64_t slot);
/* Dynamic attribute write; raises AttributeError if missing. */
void pa_dyn_set_attr(void* obj, PyAdamasStr* name, int64_t value);
/* Dunder lookup via metadata slot 7 ([__eq__, __lt__, __hash__, -1]); which = 0/1/2. */
void* pa_instance_dunder_fn(void* obj, int64_t which);
/* Unknown instance str/repr (owned); prefer_repr=1 checks __repr__ only. */
PyAdamasStr* pa_instance_str(void* obj, int64_t prefer_repr);
PyAdamasStr* pa_instance_default_str(void* obj);
/* Unknown instance truthiness: __bool__ -> __len__ -> True. */
int64_t pa_instance_truth(void* obj);
/* Call __del__ before freeing an instance on RC drop to 0 (errors are logged and swallowed). */
void pa_instance_call_del(void* p);
/* Non-zero while executing user __del__ (exc_longjmp aborts before unwinding). */
extern int pa_in_user_del;
/* Set to 1 by codegen when any class defines __del__. */
extern int64_t pa_has_del_classes;
PyAdamasStr* pa_class_name(void* cls);
PyAdamasStr* pa_class_name_any(int64_t v);
void pa_class_register_name(int64_t cid, PyAdamasStr* name);
void pa_class_names_shutdown(void);
PyAdamasStr* pa_class_repr(void* cls);
int64_t pa_isinstance_class(void* obj, void* cls);
void* pa_super_lookup(void* obj, PyAdamasStr* after_qualname, int64_t slot,
                      PyAdamasStr* name);
int64_t pa_is_exc(void* obj, PyAdamasStr* type);
int64_t pa_is_seq(void* obj);
int64_t pa_is_dict(void* obj);
PyAdamasStr* pa_any_type_name(int64_t v);
PyAdamasStr* pa_instance_type_name(int64_t v);
int64_t pa_is_slice(void* obj);
void* pa_slice_new(int64_t start, int64_t stop, int64_t step);
int64_t pa_slice_field(void* obj, int64_t idx);
int64_t pa_slice_bound_opt(int64_t v);
int64_t pa_str_eq_unknown(void* obj, PyAdamasStr* s);
int64_t pa_complex_eq_unknown(void* obj, PyAdamasComplex* c);
int64_t pa_is_str(void* obj);
/* Dynamic instance attributes (no-op/missing if class lacks an attr-dict slot). */
int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt);
void pa_attr_set(void* obj, PyAdamasStr* name, int64_t value);
int64_t pa_attr_has(void* obj, PyAdamasStr* name);
PyAdamasDict* pa_attr_dict_view(void* obj);
PyAdamasList* pa_any_iter_list(int64_t v);
/* Unknown indexing read; returns an owned reference or raises TypeError. */
int64_t pa_any_len(int64_t v);
int64_t pa_any_index(int64_t v, int64_t i);
/* Unknown indexing write/delete using the same probe and kind dispatch as pa_any_index. */
int64_t pa_any_setindex(int64_t v, int64_t k, int64_t val);
int64_t pa_any_delindex(int64_t v, int64_t k);
/* Tagged iterator materialization and dict (key, value) items helper (rt_class_container.c). */
PyAdamasList* pa_any_iter_list_t(int64_t v, int64_t tag);
PyAdamasList* pa_any_dict_items(int64_t v, int64_t tag);
/* Built-in exception class objects and zero-arg dynamic dispatch (gated by PYADAMAS_LANG_GAPS). */
void* pa_exc_class_obj(PyAdamasStr* name);
int64_t pa_exc_class_is_a(PyAdamasStr* name, void* cls);
int64_t pa_exc_subclass(void* a, void* b);
PyAdamasExcValue* pa_exc_class_value_new(void* cls, PyAdamasStr* msg);
PyAdamasExcValue* pa_exc_class_value_new_args(void* cls, PyAdamasList* args);
void pa_method_register(PyAdamasStr* qual, PyAdamasStr* meth, int64_t slot);
int64_t pa_method_call0(void* obj, PyAdamasStr* name);
int64_t pa_is_file(void* v);
int64_t pa_is_class_obj(void* v);

/* Cross-call side channel for dynamic tag arrays (written before call, cleared on entry). */
extern PA_MT_TLS int64_t pa_ptag_in;
extern PA_MT_TLS int64_t pa_ptag_len;
int64_t pa_is_complex(void* obj);

double pa_math_floor_div(double x, double y);
double pa_math_float_mod(double x, double y);
double pa_math_float_pow(double x, double y);
double pa_math_sqrt(double x);
int64_t pa_math_floor(double x);
int64_t pa_math_ceil(double x);
double pa_math_fabs(double x);
double pa_math_sin(double x);
double pa_math_cos(double x);
double pa_math_tan(double x);
double pa_math_log(double x);
double pa_math_log_explicit(double x, double base);
double pa_math_log_base(double x, double base);
double pa_math_log2(double x);
double pa_math_log10(double x);
double pa_math_exp(double x);
double pa_math_pow(double x, double y);
double pa_math_fmod(double x, double y);
double pa_math_atan2(double y, double x);
double pa_math_hypot(double x, double y);
double pa_math_degrees(double x);
double pa_math_radians(double x);
int64_t pa_math_trunc(double x);
int64_t pa_float_is_integer(double x);
int64_t pa_int_as_integer_ratio(int64_t v);
int64_t pa_float_as_integer_ratio(double x);
PyAdamasStr* pa_float_hex(double x);
PyAdamasStr* pa_int_to_bytes(int64_t v, int64_t n, int64_t little, int64_t signed_flag);
int64_t pa_int_from_bytes(PyAdamasStr* s, int64_t little);
int64_t pa_int_from_bytes_signed(PyAdamasStr* s, int64_t little, int64_t signed_flag);
double pa_float_fromhex(PyAdamasStr* s);
PyAdamasStr* pa_bytes_fromhex(PyAdamasStr* s);
double pa_math_copysign(double x, double y);
int64_t pa_math_isnan(double x);
int64_t pa_math_isinf(double x);
int64_t pa_math_isfinite(double x);
int64_t pa_math_factorial(int64_t n);
int64_t pa_math_gcd(int64_t a, int64_t b);
int64_t pa_math_lcm(int64_t a, int64_t b);
double pa_math_fsum(PyAdamasList* l);
int64_t pa_hash_value(int64_t kind, int64_t v);
int64_t pa_hash_f64(double v);
double pa_math_acos(double x);
double pa_math_asin(double x);
double pa_math_atan(double x);
double pa_math_acosh(double x);
double pa_math_asinh(double x);
double pa_math_atanh(double x);
double pa_math_cbrt(double x);
double pa_math_cosh(double x);
double pa_math_sinh(double x);
double pa_math_tanh(double x);
double pa_math_exp2(double x);
double pa_math_expm1(double x);
double pa_math_log1p(double x);
double pa_math_erf(double x);
double pa_math_erfc(double x);
double pa_math_gamma(double x);
double pa_math_lgamma(double x);
double pa_math_ulp(double x);
double pa_math_nextafter(double x, double y);
double pa_math_remainder(double x, double y);
double pa_math_ldexp(double x, int64_t i);
double pa_math_fma(double x, double y, double z);
int64_t pa_math_isclose(double a, double b, double rel_tol, double abs_tol);
PyAdamasList* pa_math_frexp(double x);
PyAdamasList* pa_math_modf(double x);
int64_t pa_math_isqrt(int64_t n);
int64_t pa_math_comb(int64_t n, int64_t k);
int64_t pa_math_perm(int64_t n, int64_t k);
int64_t pa_math_prod(PyAdamasList* l);
int64_t pa_math_sumprod(PyAdamasList* a, PyAdamasList* b);
double pa_math_dist(PyAdamasList* a, PyAdamasList* b);

int64_t pa_pow_i64(int64_t base, int64_t exp);
void pa_int_from_f64_check(double v);

int64_t pa_abs_i64(int64_t v);
int64_t pa_any_contains(int64_t hay, int64_t needle);
int64_t pa_dyn_get_attr_need(void* obj, PyAdamasStr* name_s);
int64_t pa_dyn_get_attr_or(void* obj, PyAdamasStr* name_s, int64_t dflt);
int64_t pa_dyn_has_attr(void* obj, PyAdamasStr* name_s);
