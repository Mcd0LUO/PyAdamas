/* Language-gaps exception registry, method registry and file-like dispatch
   closing runtime/rt_lang.c (31/31 exports). */
/* Language-gaps runtime support (gated by pa_lang_gaps_rt):
 * 1. Builtin exception class singletons (GC-rooted, immortal references).
 * 2. Runtime qualname.method -> vtable slot table for dynamic 0-arg calls and file-like dispatch.
 * Table nodes/names are malloc-owned and freed atexit (do not dec heap class objects after GcShutdown). */
#include "rt_internal.h"
#include <stdint.h>
extern int64_t kernel_rt_lang_name_fits(int64_t n, int64_t limit);
extern int64_t kernel_rt_lang_method_slot_ok(int64_t slot);
extern int64_t kernel_rt_lang_tail_off(const uint8_t* s, int64_t n);
extern int64_t kernel_rt_lang_magic_eq(int64_t magic, int64_t want);

/* Process-wide gate set by LangGapsEnable at entry when enabled; no-op when 0. */
int pa_lang_gaps_rt;
void pa_lang_gaps_enable(void) { pa_lang_gaps_rt = 1; }


typedef struct ExcClassReg {
    char* name;
    PyAdamasClass* cls;   /* permanent ref (rc>=1); address registered as GC root */
    struct ExcClassReg* next;
} ExcClassReg;

static ExcClassReg* exc_class_regs;

/* Probe RC registry before checking class magic; safe for arbitrary unknown words. */
static PyAdamasClass* lang_as_class(void* p) {
    if (!pa_unknown_is_heap((int64_t)(uintptr_t)p)) return NULL;
    PyAdamasClass* c = (PyAdamasClass*)p;
    return c->magic == PYADAMAS_CLASS_MAGIC ? c : NULL;
}

void* pa_exc_class_obj(PyAdamasStr* name) {
    if (!name || !kernel_rt_lang_name_fits(name->len, 128))
        pa_raise_c("ValueError", "exception class name too long");
    char buf[128];
    memcpy(buf, name->data, (size_t)name->len);
    buf[name->len] = '\0';
    for (ExcClassReg* r = exc_class_regs; r; r = r->next)
        if (strcmp(r->name, buf) == 0) {
            pa_rc_inc(r->cls);
            return r->cls;
        }
    ExcClassReg* r = (ExcClassReg*)malloc(sizeof(ExcClassReg));
    if (!r) panic_c("out of memory");
    r->name = (char*)malloc((size_t)name->len + 1);
    if (!r->name) panic_c("out of memory");
    memcpy(r->name, buf, (size_t)name->len + 1);
    /* Register GC root slot before allocating the class object. */
    r->cls = NULL;
    r->next = exc_class_regs;
    exc_class_regs = r;
    pa_gc_add_roots((void**)&r->cls, 1);
    PyAdamasStr* nm = str_new(buf, name->len);
    r->cls = (PyAdamasClass*)pa_class_new(-1, 0, NULL, nm);
    pa_rc_inc(r->cls);   /* caller gets +1; registry keeps initial ref */
    return r->cls;
}

/* Registered qualnames carry exception identity; entry/builtin exceptions match short names. */
static const char* lang_plain_name(const char* q) {
    if (pa_exc_is_registered(q)) return q;
    int64_t n = (int64_t)strlen(q);
    return q + kernel_rt_lang_tail_off((const uint8_t*)q, n);
}

/* Check whether an unknown word is a runtime class object (safe on any machine word). */
int64_t pa_is_class_obj(void* v) {
    return lang_as_class(v) ? 1 : 0;
}

/* Check caught exception name against stored exception class object via exc_is_a chain. */
int64_t pa_exc_class_is_a(PyAdamasStr* name, void* cls) {
    if (!name) return 0;
    if (!pa_is_str(name))
        pa_raise_c("TypeError", "issubclass() arg 1 must be a class");
    PyAdamasClass* c = lang_as_class(cls);
    if (!c || !c->name)
        pa_raise_c("TypeError", "issubclass() arg 2 must be a class or tuple of classes");
    char buf[128];
    if (!kernel_rt_lang_name_fits(name->len, (int64_t)sizeof(buf))) return 0;
    memcpy(buf, name->data, (size_t)name->len);
    buf[name->len] = '\0';
    return exc_is_a(buf, lang_plain_name(c->name->data)) ? 1 : 0;
}

/* Runtime issubclass check for exception class objects. */
int64_t pa_exc_subclass(void* a, void* b) {
    PyAdamasClass* ca = lang_as_class(a);
    PyAdamasClass* cb = lang_as_class(b);
    if (!ca || !ca->name)
        pa_raise_c("TypeError", "issubclass() arg 1 must be a class");
    if (!cb || !cb->name)
        pa_raise_c("TypeError", "issubclass() arg 2 must be a class or tuple of classes");
    return exc_is_a(lang_plain_name(ca->name->data), lang_plain_name(cb->name->data)) ? 1 : 0;
}

/* Extract actual class name when an exception class object is used as a constructor. */
static PyAdamasStr* lang_exc_type_name(PyAdamasClass* c) {
    const char* plain = lang_plain_name(c->name->data);
    return str_new(plain, (int64_t)strlen(plain));
}

PyAdamasExcValue* pa_exc_class_value_new(void* cls, PyAdamasStr* msg) {
    PyAdamasClass* c = lang_as_class(cls);
    if (!c || !c->name)
        pa_raise_c("TypeError", "exceptions must derive from BaseException");
    PyAdamasStr* tn = lang_exc_type_name(c);
    pa_rc_temp(tn);   /* keep alive on temp stack across allocation */
    PyAdamasExcValue* v = pa_exc_value_new(tn, msg);
    pa_rc_temp_take(tn);
    pa_rc_dec(tn);
    return v;
}

PyAdamasExcValue* pa_exc_class_value_new_args(void* cls, PyAdamasList* args) {
    PyAdamasClass* c = lang_as_class(cls);
    if (!c || !c->name)
        pa_raise_c("TypeError", "exceptions must derive from BaseException");
    PyAdamasStr* tn = lang_exc_type_name(c);
    pa_rc_temp(tn);
    PyAdamasExcValue* v = pa_exc_value_new_args(tn, args);
    pa_rc_temp_take(tn);
    pa_rc_dec(tn);
    return v;
}


typedef struct MethodReg {
    char* qual;     /* qualified name mod.Class (matches vtable metadata m[4]) */
    char* meth;
    int64_t slot;
    struct MethodReg* next;
} MethodReg;

static MethodReg* method_regs;

static char* lang_strdup(PyAdamasStr* s) {
    char* p = (char*)malloc((size_t)s->len + 1);
    if (!p) panic_c("out of memory");
    memcpy(p, s->data, (size_t)s->len);
    p[s->len] = '\0';
    return p;
}

void pa_method_register(PyAdamasStr* qual, PyAdamasStr* meth, int64_t slot) {
    if (!qual || !meth || !kernel_rt_lang_method_slot_ok(slot)) return;
    MethodReg* r = (MethodReg*)malloc(sizeof(MethodReg));
    if (!r) panic_c("out of memory");
    r->qual = lang_strdup(qual);
    r->meth = lang_strdup(meth);
    r->slot = slot;
    r->next = method_regs;   /* prepend so redefinitions shadow older entries */
    method_regs = r;
}

static const MethodReg* lang_method_lookup(const char* qual, const char* meth) {
    for (const MethodReg* r = method_regs; r; r = r->next)
        if (strcmp(r->qual, qual) == 0 && strcmp(r->meth, meth) == 0)
            return r;
    return NULL;
}

/* Walk instance MRO (meta = vt-7: m[2]=vtable, m[3]=own_slots, m[4]=qualname) and return
   the overriding slot implementation, or raise AttributeError. */
static void* lang_method_fn(void* obj, const char* meth) {
    if (pa_unknown_is_heap((int64_t)(uintptr_t)obj)) {
        PyAdamasRc* h = (PyAdamasRc*)obj - 1;
        if (h->kind == PYADAMAS_RC_INSTANCE) {
            const int64_t* vt = *(const int64_t**)obj;
            if (vt) {
                const int64_t* meta = vt - 10;
                const int64_t* mro = (const int64_t*)(uintptr_t)meta[0];
                int64_t n = mro ? mro[0] : 0;
                for (int64_t i = 1; i <= n; ++i) {
                    const int64_t* m = (const int64_t*)(uintptr_t)mro[i];
                    if (!m) continue;
                    const char* cn = (const char*)(uintptr_t)m[4];
                    if (!cn) continue;
                    const MethodReg* r = lang_method_lookup(cn, meth);
                    if (!r) continue;
                    const int64_t* own = (const int64_t*)(uintptr_t)m[3];
                    int64_t k = own ? own[0] : 0;
                    int found = 0;
                    for (int64_t j = 1; j <= k; ++j)
                        if (own[j] == r->slot) { found = 1; break; }
                    if (!found) continue;
                    const int64_t* ovt = (const int64_t*)(uintptr_t)m[2];
                    if (!ovt) continue;
                    void* fn = (void*)(uintptr_t)ovt[r->slot];
                    if (fn) return fn;
                }
            }
        }
    }
    char buf[192];
    snprintf(buf, sizeof buf, "object has no attribute '%s'", meth);
    pa_raise_c("AttributeError", buf);
    return NULL;
}

/* Zero-arg dynamic call (e.g. closing().close()); supports file objects and class instances.
   Caller expects None/scalar return only (heap returns are not retained here). */
int64_t pa_method_call0(void* obj, PyAdamasStr* name) {
    char meth[128];
    if (!name || !kernel_rt_lang_name_fits(name->len, (int64_t)sizeof(meth)))
        pa_raise_c("AttributeError", "method name too long");
    memcpy(meth, name->data, (size_t)name->len);
    meth[name->len] = '\0';
    if (!obj) {
        char buf[192];
        snprintf(buf, sizeof buf, "'NoneType' object has no attribute '%s'", meth);
        pa_raise_c("AttributeError", buf);
    }
    if (pa_is_file(obj)) {
        if (strcmp(meth, "close") == 0) {
            pa_file_close((PyAdamasFile*)obj);
            return 0;
        }
        char buf[192];
        snprintf(buf, sizeof buf, "'file' object has no attribute '%s'", meth);
        pa_raise_c("AttributeError", buf);
    }
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(obj, meth);
    return fn(obj);
}

/* Instance-side dispatch for non-file FileLike objects delegated from rt_file.c.
   Supports int/str/ptr args and +1 heap returns; defaults are passed explicitly by callers. */

PyAdamasStr* pa_fileinst_read(void* v, int64_t n) {
    PyAdamasStr* (*fn)(void*, int64_t) =
        (PyAdamasStr* (*)(void*, int64_t))lang_method_fn(v, "read");
    return fn(v, n);
}
PyAdamasStr* pa_fileinst_readline(void* v, int64_t n) {
    PyAdamasStr* (*fn)(void*, int64_t) =
        (PyAdamasStr* (*)(void*, int64_t))lang_method_fn(v, "readline");
    return fn(v, n);
}
PyAdamasList* pa_fileinst_readlines(void* v, int64_t hint) {
    PyAdamasList* (*fn)(void*, int64_t) =
        (PyAdamasList* (*)(void*, int64_t))lang_method_fn(v, "readlines");
    return fn(v, hint);
}
int64_t pa_fileinst_write(void* v, PyAdamasStr* s) {
    int64_t (*fn)(void*, PyAdamasStr*) =
        (int64_t (*)(void*, PyAdamasStr*))lang_method_fn(v, "write");
    return fn(v, s);
}
void pa_fileinst_writelines(void* v, PyAdamasList* l) {
    void (*fn)(void*, PyAdamasList*) =
        (void (*)(void*, PyAdamasList*))lang_method_fn(v, "writelines");
    fn(v, l);
}
int64_t pa_fileinst_seek(void* v, int64_t off, int64_t whence) {
    int64_t (*fn)(void*, int64_t, int64_t) =
        (int64_t (*)(void*, int64_t, int64_t))lang_method_fn(v, "seek");
    return fn(v, off, whence);
}
int64_t pa_fileinst_tell(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "tell");
    return fn(v);
}
int64_t pa_fileinst_truncate(void* v, int64_t size) {
    int64_t (*fn)(void*, int64_t) =
        (int64_t (*)(void*, int64_t))lang_method_fn(v, "truncate");
    return fn(v, size);
}
void pa_fileinst_close(void* v) {
    void (*fn)(void*) = (void (*)(void*))lang_method_fn(v, "close");
    fn(v);
}
void pa_fileinst_flush(void* v) {
    void (*fn)(void*) = (void (*)(void*))lang_method_fn(v, "flush");
    fn(v);
}
int64_t pa_fileinst_closed(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "closed");
    return fn(v);
}
int64_t pa_fileinst_fileno(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "fileno");
    return fn(v);
}
int64_t pa_fileinst_isatty(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "isatty");
    return fn(v);
}
int64_t pa_fileinst_readable(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "readable");
    return fn(v);
}
int64_t pa_fileinst_writable(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "writable");
    return fn(v);
}
int64_t pa_fileinst_seekable(void* v) {
    int64_t (*fn)(void*) = (int64_t (*)(void*))lang_method_fn(v, "seekable");
    return fn(v);
}
/* FileLike instances do not expose PyAdamasFile fields (name/mode/encoding/errors). */
PyAdamasStr* pa_fileinst_name(void* v) {
    (void)v;
    pa_raise_c("AttributeError", "file-like object has no attribute 'name'");
    return NULL;
}
PyAdamasStr* pa_fileinst_mode(void* v) {
    (void)v;
    pa_raise_c("AttributeError", "file-like object has no attribute 'mode'");
    return NULL;
}
PyAdamasStr* pa_fileinst_encoding(void* v) {
    (void)v;
    pa_raise_c("AttributeError", "file-like object has no attribute 'encoding'");
    return NULL;
}
PyAdamasStr* pa_fileinst_errors(void* v) {
    (void)v;
    pa_raise_c("AttributeError", "file-like object has no attribute 'errors'");
    return NULL;
}

/* Traceback RC object wrapping a cloned malloc physical frame chain (rodata borrowed strings).
 * Freed by pa_trace_free in destroy; no GC out-edges. */

#define PYADAMAS_TB_MAGIC 0x54424652414d4501LL  /* "TBFRAME" version 1 */
typedef struct PyAdamasTb {
    int64_t magic;
    PyAdamasTraceFrame* frames;  /* owned malloc chain, outer -> inner */
} PyAdamasTb;

void tb_destroy(void* p) {
    PyAdamasTb* tb = (PyAdamasTb*)p;
    pa_trace_free(tb->frames);
}
#define pilot_tb_destroy tb_destroy

static PyAdamasTb* tb_new(PyAdamasTraceFrame* frames) {
    PyAdamasTb* tb = (PyAdamasTb*)rc_alloc((int64_t)sizeof(PyAdamasTb),
                                           pilot_tb_destroy, NULL, PYADAMAS_RC_OBJ_TB);
    tb->magic = PYADAMAS_TB_MAGIC;
    tb->frames = frames;
    return tb;
}

static PyAdamasTb* tb_check(void* p) {
    if (!p || !pa_unknown_is_heap((int64_t)(uintptr_t)p))
        pa_raise_c("TypeError", "expected a traceback object");
    PyAdamasTb* tb = (PyAdamasTb*)p;
    if (!kernel_rt_lang_magic_eq(tb->magic, PYADAMAS_TB_MAGIC))
        pa_raise_c("TypeError", "expected a traceback object");
    return tb;
}

/* sys.exc_info(): returns (exc_class, exc_value, tb) inside except, or (None, None, None) outside. */
PyAdamasList* pa_exc_info(void) {
    if (!current_exc)
        return pa_tuple_new_filled(3, 1, 0, 0,
                                   (int64_t)(uintptr_t)pa_dyn_none(), 0);
    /* Keep tuple rooted on temp stack across element allocations. */
    PyAdamasStr* tn = str_new(current_exc->type, (int64_t)strlen(current_exc->type));
    pa_rc_temp(tn);
    void* cls = pa_exc_class_obj(tn);
    pa_rc_temp(cls);
    /* Release temp ownership before dec so dec->0 cannot UAF on a subsequent temp_take. */
    pa_rc_temp_take(tn);
    pa_rc_dec(tn);
    PyAdamasExcValue* val = pa_exc_value_from_exc(current_exc);
    pa_rc_temp(val);
    PyAdamasTb* tb = tb_new(pa_trace_clone(current_exc->phys));
    pa_rc_temp(tb);
    PyAdamasList* t = pa_tuple_new_filled(3, 1, (int64_t)(uintptr_t)cls,
                                         (int64_t)(uintptr_t)val,
                                         (int64_t)(uintptr_t)tb, 0);
    /* Remove tuple from temp stack without dec after ownership transfer. */
    pa_rc_temp_take(cls);
    pa_rc_temp_take(val);
    pa_rc_temp_take(tb);
    return t;
}

/* Materialize traceback as outer->inner list[(file, line, func)]; None yields [].
   Inner tuples are mixed kind 2; outer list is heap kind 1. */
PyAdamasList* pa_tb_frames(void* p) {
    if (!p || pa_any_is_none((int64_t)(uintptr_t)p)) return pa_list_new(0, 1);
    PyAdamasTb* tb = tb_check(p);
    int64_t n = 0;
    for (const PyAdamasTraceFrame* f = tb->frames; f; f = f->next) ++n;
    PyAdamasList* out = pa_list_new(n, 1);
    pa_rc_temp(out);
    for (const PyAdamasTraceFrame* f = tb->frames; f; f = f->next) {
        PyAdamasStr* fs = str_new(f->file, (int64_t)strlen(f->file));
        pa_rc_temp(fs);
        PyAdamasStr* fn = str_new(f->func, (int64_t)strlen(f->func));
        pa_rc_temp(fn);
        PyAdamasList* tup = pa_list_new(3, 2);
        pa_rc_temp(tup);
        pa_list_append(tup, (int64_t)(uintptr_t)fs, 1);
        pa_list_append(tup, (int64_t)f->line, 0);
        pa_list_append(tup, (int64_t)(uintptr_t)fn, 1);
        pa_list_append(out, (int64_t)(uintptr_t)tup, 1);
        pa_rc_temp_take(fs);
        pa_rc_temp_take(fn);
        pa_rc_temp_take(tup);
    }
    pa_rc_temp_take(out);
    return out;
}

/* Free malloc registry nodes/strings only; GC shutdown owns heap class objects. */
static void lang_shutdown(void) {
    while (exc_class_regs) {
        ExcClassReg* r = exc_class_regs;
        exc_class_regs = r->next;
        free(r->name);
        free(r);
    }
    while (method_regs) {
        MethodReg* r = method_regs;
        method_regs = r->next;
        free(r->qual);
        free(r->meth);
        free(r);
    }
}

static void __attribute__((constructor)) lang_install_shutdown(void) {
    atexit(lang_shutdown);
}

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))
MARK(pa_exc_class_is_a);
MARK(pa_exc_class_obj);
MARK(pa_exc_class_value_new);
MARK(pa_exc_class_value_new_args);
MARK(pa_exc_info);
MARK(pa_exc_subclass);
MARK(pa_fileinst_close);
MARK(pa_fileinst_closed);
MARK(pa_fileinst_encoding);
MARK(pa_fileinst_errors);
MARK(pa_fileinst_fileno);
MARK(pa_fileinst_flush);
MARK(pa_fileinst_isatty);
MARK(pa_fileinst_mode);
MARK(pa_fileinst_name);
MARK(pa_fileinst_read);
MARK(pa_fileinst_readable);
MARK(pa_fileinst_readline);
MARK(pa_fileinst_readlines);
MARK(pa_fileinst_seek);
MARK(pa_fileinst_seekable);
MARK(pa_fileinst_tell);
MARK(pa_fileinst_truncate);
MARK(pa_fileinst_writable);
MARK(pa_fileinst_write);
MARK(pa_fileinst_writelines);
MARK(pa_is_class_obj);
MARK(pa_lang_gaps_enable);
MARK(pa_method_call0);
MARK(pa_method_register);
MARK(pa_tb_frames);
