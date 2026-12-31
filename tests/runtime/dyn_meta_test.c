// Dynamic dispatch data-layer unit test.
// Build class metadata / vtable / MRO / name table directly and check name -> slot resolution.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "rt_internal.h"

// rt_dyn.c instance/error paths reference rc_index_has / pa_raise_c / attribute table; this test takes pure-function paths only, so stub them.
int rc_index_off = 1;  // no RC index in this test: lookups always fail, pure-function path
int pa_rc_stats_on_fast = 0;
int pa_rc_atomic_enabled = 0;
void pa_rc_inc_slow(void* p) { (void)p; }
int64_t pa_any_from_f64(double v) { (void)v; return 0; }
int64_t pa_dyn_bool(int64_t b) { return b; }
int64_t pa_any_to_i64(int64_t v) { return v; }
int64_t pa_truth_unknown(int64_t v) { return v != 0; }
PA_MT_TLS int64_t pa_dyn_boxret = 0;
PA_MT_TLS int64_t pa_dyn_argbox = 0;
PA_MT_TLS int64_t pa_dyn_ret_f64 = 0;
int64_t pa_attr_has(void* obj, PyAdamasStr* name) {
    (void)obj;
    (void)name;
    return 0;
}
int64_t pa_attr_get(void* obj, PyAdamasStr* name, int64_t dflt) {
    (void)obj;
    (void)name;
    return dflt;
}
void pa_attr_set(void* obj, PyAdamasStr* name, int64_t value) {
    (void)obj;
    (void)name;
    (void)value;
}
double pa_any_to_f64(int64_t v) {
    (void)v;
    return 0.0;
}
int rc_index_has(PyAdamasRc* h) {
    (void)h;
    return 0;
}

_Noreturn void pa_raise_c(const char* type, const char* msg) {
    (void)type;
    (void)msg;
    abort();
}

// Dynamic attribute reads/writes conservatively retain/release unknown values and hit the GC write barrier;
// this test takes no instance paths, so stub as identity / no-op.
int64_t pa_rc_inc_unknown(int64_t v) {
    return v;
}

void pa_rc_dec_unknown(int64_t v) {
    (void)v;
}

void pa_gc_write_barrier(int64_t v) {
    (void)v;
}

// rt_dyn.c's full resolution/fallback paths reference unknown heap probes (static inline
// pa_unknown_is_heap expands to these symbols) and fallback closure construction. This test
// takes pure-function paths only (name -> slot), so stub everything here.
int pa_any_stats_on;
int pa_nanbox_on;
int pa_nanbox_int_tag;
int64_t pa_stat_unknown_is_heap;
int pa_gc_phase_fast = 0;
void pa_rc_dec_slow(void* p) { (void)p; }
int pa_unknown_is_heap_slow(int64_t v) {
    (void)v;
    return 0;
}

void pa_rc_temp_unknown(int64_t v) {
    (void)v;
}

void pa_rc_temp(void* p) {
    (void)p;
}

void pa_rc_temp_take(void* p) {
    (void)p;
}

PyAdamasList* pa_list_new(int64_t cap, int64_t elem_kind) {
    (void)cap;
    (void)elem_kind;
    return NULL;
}

void pa_list_append(PyAdamasList* l, int64_t v, int64_t heap) {
    (void)l;
    (void)v;
    (void)heap;
}

void* pa_closure_new(int64_t code, int64_t n_caps) {
    (void)code;
    (void)n_caps;
    return NULL;
}

// rt_dyn.c's native-receiver dispatch (Path dynamic attrs / keyword methods) references path entry points;
// this test takes no native-receiver paths, so stub them (same convention as rc/attr above).
PyAdamasPath* pa_path_parent(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasStr* pa_path_name(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasStr* pa_path_stem(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasStr* pa_path_suffix(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasList* pa_path_parts(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasStr* pa_path_read_text(PyAdamasPath* p, PyAdamasStr* enc, PyAdamasStr* errs) {
    (void)p;
    (void)enc;
    (void)errs;
    return NULL;
}
int64_t pa_path_mkdir(PyAdamasPath* p, int64_t mode, int64_t parents, int64_t exist_ok) {
    (void)p;
    (void)mode;
    (void)parents;
    (void)exist_ok;
    return 0;
}
int64_t pa_path_write_text(PyAdamasPath* p, PyAdamasStr* text, PyAdamasStr* enc, PyAdamasStr* errs) {
    (void)p;
    (void)text;
    (void)enc;
    (void)errs;
    return 0;
}
PyAdamasStr* pa_any_path_str(int64_t v) { (void)v; return NULL; }
int64_t pa_path_exists(PyAdamasPath* p) { (void)p; return 0; }
int64_t pa_path_is_file(PyAdamasPath* p) { (void)p; return 0; }
int64_t pa_path_is_dir(PyAdamasPath* p) { (void)p; return 0; }
int64_t pa_path_is_absolute(PyAdamasPath* p) { (void)p; return 0; }
PyAdamasStr* pa_path_read_bytes(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasList* pa_path_iterdir(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasPath* pa_path_resolve(PyAdamasPath* p) { (void)p; return NULL; }
PyAdamasPath* pa_path_absolute(PyAdamasPath* p) { (void)p; return NULL; }
int64_t pa_path_touch(PyAdamasPath* p) { (void)p; return 0; }
PyAdamasList* pa_path_glob(PyAdamasPath* p, PyAdamasStr* pat) {
    (void)p;
    (void)pat;
    return NULL;
}
PyAdamasList* pa_path_rglob(PyAdamasPath* p, PyAdamasStr* pat) {
    (void)p;
    (void)pat;
    return NULL;
}
PyAdamasPath* pa_path_with_suffix(PyAdamasPath* p, PyAdamasStr* suf) {
    (void)p;
    (void)suf;
    return NULL;
}
PyAdamasPath* pa_path_with_name(PyAdamasPath* p, PyAdamasStr* nm) {
    (void)p;
    (void)nm;
    return NULL;
}
PyAdamasPath* pa_path_relative_to(PyAdamasPath* p, PyAdamasStr* base) {
    (void)p;
    (void)base;
    return NULL;
}

int main(void) {
    // Base class: get -> slot 0.
    static int64_t base_names[] = {1, (int64_t)(uintptr_t)"get", 0, 0, 0, 0, 0};
    static int64_t base_meta[10];
    static int64_t base_mro[2];
    static int64_t base_vt[2];
    base_meta[0] = (int64_t)(uintptr_t)base_mro;
    base_meta[7] = 0x1111;
    base_mro[0] = 1;
    base_mro[1] = (int64_t)(uintptr_t)base_meta;
    base_vt[0] = (int64_t)(uintptr_t)0xAAAA;

    // Derived class: get2 -> slot 0, MRO = [self, base].
    static int64_t der_names[] = {1, (int64_t)(uintptr_t)"get2", 0, 0, 0, 0, 0, 0};
    static int64_t der_meta[10];
    static int64_t der_mro[3];
    static int64_t der_vt[2];
    der_meta[0] = (int64_t)(uintptr_t)der_mro;
    der_meta[7] = 0x2222;
    der_mro[0] = 2;
    der_mro[1] = (int64_t)(uintptr_t)der_meta;
    der_mro[2] = (int64_t)(uintptr_t)base_meta;
    der_vt[0] = (int64_t)(uintptr_t)0xBBBB;

    // Registry: stable_id -> names.
    // Registry entry: {stable_id, names_ptr, fields_ptr} (3 words).
    static int64_t reg[] = {2, 0x1111, 0, 0, 0x2222, 0, 0};
    reg[2] = (int64_t)(uintptr_t)base_names;
    reg[5] = (int64_t)(uintptr_t)der_names;
    pa_dyn_register_meta(reg);

    assert(pa_dyn_slot_in_vtable(base_vt, "get") == 0);
    assert(pa_dyn_slot_in_vtable(base_vt, "nope") == -1);
    // Derived class's own method + inherited method (MRO walk).
    assert(pa_dyn_slot_in_vtable(der_vt, "get2") == 0);
    assert(pa_dyn_slot_in_vtable(der_vt, "get") == 0);
    assert(pa_dyn_slot_in_vtable(der_vt, "nope") == -1);
    assert(pa_dyn_slot_in_vtable(NULL, "get") == -1);


    // Inline cache: monomorphic hit, re-resolve when class changes.
    static int64_t cache[2];
    assert(pa_dyn_slot_cached(cache, base_vt, "get") == 0);
    assert(cache[0] == 0x1111 && cache[1] == 0);
    // Hit: even dirtying the registry must not trigger another lookup (result comes from cache).
    assert(pa_dyn_slot_cached(cache, base_vt, "get") == 0);
    // Class switch: cache is overwritten with the derived class.
    assert(pa_dyn_slot_cached(cache, der_vt, "get2") == 0);
    assert(cache[0] == 0x2222);
    // Unknown names do not pollute the cache.
    static int64_t cache2[2];
    assert(pa_dyn_slot_cached(cache2, der_vt, "nope") == -1);
    assert(cache2[0] == 0 && cache2[1] == 0);
    assert(pa_dyn_fn_cached(cache2, base_vt, "get") == (void*)(uintptr_t)0xAAAA);

    printf("dyn_meta ok\n");
    return 0;
}
