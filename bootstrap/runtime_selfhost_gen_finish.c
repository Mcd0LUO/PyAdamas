/* Generator, coroutine frame and builtin-iterator wrappers closing runtime/rt_gen.c
   (20/20 exports). Frame magic, await magic and dynamic scalar boxing decisions run as kernels. */
#include "rt_internal.h"

extern int64_t kernel_rt_gen_magic(int64_t kind);
extern int64_t kernel_rt_gen_is_await_magic(int64_t magic);
extern int64_t kernel_rt_dynamic_scalar_action(int64_t v, int64_t box);
extern int64_t kernel_rt_next_default_none(int64_t box);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

/* Release side-table registration helper (defined at end of file). */
static void gen_rel_register(void* resume, void (*release)(void*));


/* PEP 479: convert escaping StopIteration into RuntimeError in place, preserving traceback. */
void pa_exc_pep479(PyAdamasException* e, const char* msg) {
    if (!e || !exc_is_a(e->type, "StopIteration")) return;
    pa_exc_generator_error(e, msg);
}

void pa_exc_generator_error(PyAdamasException* e, const char* msg) {
    size_t mn = strlen(msg);
    char* ty = (char*)malloc(sizeof("RuntimeError"));
    char* ms = (char*)malloc(mn + 1);
    if (!ty || !ms) panic_c("out of memory");
    memcpy(ty, "RuntimeError", sizeof("RuntimeError"));
    memcpy(ms, msg, mn + 1);
    free(e->type);
    free(e->message);
    e->type = ty;
    e->message = ms;
    /* Subsequent observations must see RuntimeError rather than StopIteration. */
    e->no_args = false;
    e->translated = true;
}

/* Frame payload: [state][status][sent][out][resume][closing][kind][waiter][exc][cur][slot...]
   status: 0 unstarted/suspended, 1 done, 2 failed, 3 awaiting, 4 queued.
   kind: 0 generator, PYADAMAS_CORO_MAGIC coroutine. cur is a borrowed observation pointer. */

void pa_gen_finalize(void* g);
void pa_handler_discard_record(void* p);
void pa_gen_release_handlers(void* g);

/* Unwind handler_top back to stop (exclusive), returning popped records to freelist. */
static void unwind_handlers_to(PyAdamasHandler* stop) {
    while (handler_top && handler_top != stop) {
        PyAdamasHandler* dead = handler_top;
        handler_top = dead->prev;
        pa_handler_discard_record(dead);
    }
    handler_top = stop;
}

static void pilot_gen_destroy(void* g) {
    /* Run pending finally/__exit__ on RC drop, swallowing exceptions raised during cleanup. */
    int64_t* p = (int64_t*)g;
    if (p[8]) {
        exc_free((PyAdamasException*)p[8]);
        p[8] = 0;
    }
    if (p[7]) {
        pa_rc_dec((void*)p[7]);
        p[7] = 0;
    }
    pa_gen_finalize(g);
    // After finalize, frame is terminal (p[1] != 0) and will not resume.
    // Return any pending handler records owned by this frame to the freelist.
    pa_gen_release_handlers(g);
    // Release any unclaimed return value left in out.
    if (p[3]) {
        pa_rc_dec_unknown(p[3]);
        p[3] = 0;
    }
}

void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind) {
    if (n_slots < 0) panic_c("negative generator slot count");
    int64_t size = (PYADAMAS_GEN_HEADER + n_slots) * 8;
    void* g = rc_alloc(size, pilot_gen_destroy, (void (*)(void*))(uintptr_t)release, PYADAMAS_RC_OBJ_GEN);
    int64_t* p = (int64_t*)g;
    p[0] = 0;      /* state */
    p[1] = 0;      /* status */
    p[2] = 0;      /* sent */
    p[3] = 0;      /* out */
    p[4] = resume; /* code address, not a heap object */
    p[5] = 0;      /* closing */
    p[6] = kernel_rt_gen_magic(kind);
    p[7] = 0;      /* waiter */
    p[8] = 0;      /* pending injected exception (malloc PyAdamasException*) */
    p[9] = 0;      /* currently awaited awaitable (borrowed observation pointer) */
    gen_rel_register((void*)(uintptr_t)resume, (void (*)(void*))(uintptr_t)release);
    return g;
}

/* Release heap slots via generated gcrel (idempotent). */
void pa_gen_release_slots(void* g) {
    if (!g) return;
    /* Release callback is looked up in the resume side table rather than stored in the RC header. */
    pa_gen_release_indirect(g);
}

/* Status 5 is reserved for an active synchronous frame. Check before
   touching sent, exception or close state, including indirect re-entry. */
static void gen_check_idle(const int64_t* p) {
    if (p && p[1] == 5) pa_raise_c("ValueError", "generator already executing");
}

static int64_t pilot_gen_run(void* g, int64_t sent, int* done) {
    int64_t* p = (int64_t*)g;
    gen_check_idle(p);
    if (p[1]) {
        *done = 1;
        return 0;
    }
    void* previous_owner = pa_gen_owner;
    p[2] = sent;
    p[5] = 0;
    /* Catch exceptions escaping resume, mark frame aborted (2) so destroy will not rerun
           finally/__exit__, then rethrow to caller. */
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* stack record: never return to freelist */
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_node_depth;
    /* Generator bodies always use the setjmp path; temporarily clear pa_eh_depth so
           exc_longjmp does not unwind past this setjmp when the caller is in a zero-cost try. */
    int saved_eh_depth = pa_eh_depth;
    pa_eh_depth = 0;
    if (PA_SETJMP(h.env) != 0) {
        // Return handler records pushed inside resume between h.prev and handler_top
        // (exclusive) to the freelist. Snapshot h.prev before mutating handler_top
        // so loop termination stays valid and stack variable h is never freed.
        pa_gen_set_handler_owner(previous_owner);
        unwind_handlers_to(h.prev);
        p[1] = 2;
        p[5] = 0;
        p[2] = 0;
        p[3] = 0;
        /* Exception skipped resume epilogue cleanup; release frame heap slots now. */
        pa_gen_release_slots(g);
        pa_rc_cleanup(h.mark);
        /* Restore caller exception context. */
        pa_exc_unwind(exc_depth0);
        /* PEP 479: convert escaping StopIteration before attaching traceback frame. */
        pa_exc_pep479(pending_exc, "generator raised StopIteration");
        pa_trace_attach(pending_exc, g);
        pa_eh_depth = saved_eh_depth;
        exc_longjmp();
    }
    p[1] = 5;
    pa_gen_set_handler_owner(g);
    ((void (*)(void*, int64_t))(uintptr_t)p[4])(g, sent);
    if (p[1] == 5) p[1] = 0;
    pa_gen_set_handler_owner(previous_owner);
    handler_top = h.prev;
    pa_eh_depth = saved_eh_depth;
    /* Fast path: skip cross-TU cleanup when resume left exception context and temp stack unchanged. */
    if (pa_exc_node_depth != exc_depth0) pa_exc_unwind(exc_depth0);
    if (temp_len != h.mark) pa_rc_cleanup(h.mark);
    if (p[1]) {
        pa_eh_depth = saved_eh_depth;
        *done = 1;
        return 0;
    }
    *done = 0;
    int64_t v = p[3];
    p[3] = 0;  /* ownership transferred to caller */
    return v;
}

/* A built-in iterator uses the generator consumption protocol, but owns
   its source and cursor independently of all other iterators. */
enum { ITER_SEQ, ITER_KEYS, ITER_SET, ITER_TEXT, ITER_BYTES, ITER_RANGE, ITER_DYNAMIC };
enum { ITER_RAW_FLOAT = 4, ITER_BOX_FLOAT = 5 };
typedef struct {
    int64_t header[PYADAMAS_GEN_HEADER];
    int64_t source;
    int64_t kind, own, index, length, version;
} PaBuiltinIter;

static void iter_release(void* frame) {
    PaBuiltinIter* it = frame;
    /* Trial/restore must count this edge without clearing a live iterator. */
    pa_gen_slot_release(&it->source, 1);
}

static void iter_resume(void* frame, int64_t sent) {
    PaBuiltinIter* it = frame;
    int64_t* p = it->header;
    void* source = (void*)(uintptr_t)it->source;
    if (p[5] || !source) goto exhausted;
    if (p[8]) {
        exc_free(pending_exc);
        pending_exc = (PyAdamasException*)(uintptr_t)p[8];
        p[8] = 0;
        exc_longjmp();
    }
    if (!pa_any_is_none(sent)) pa_raise_c("AttributeError", "iterator has no send method");
    int64_t i = it->index, value;
    if (it->kind == ITER_KEYS || it->kind == ITER_SET) {
        PyAdamasDict* d = source;
        if (d->len != it->length)
            pa_raise_c("RuntimeError", it->kind == ITER_KEYS ? "dictionary changed size during iteration" : "Set changed size during iteration");
        if (it->kind == ITER_KEYS && pa_dict_version(d) != it->version)
            pa_raise_c("RuntimeError", "dictionary keys changed during iteration");
        if (i >= d->len) goto exhausted;
        value = pa_dict_key_at(d, i);
    } else if (it->kind == ITER_SEQ) {
        PyAdamasList* seq = source;
        if (i >= seq->len) goto exhausted;
        value = pa_list_get(seq, i);
    } else if (it->kind == ITER_RANGE) {
        if (i >= pa_range_len(source)) goto exhausted;
        value = pa_range_get(source, i);
    } else {
        PyAdamasStr* text = source;
        if (i >= text->pub) goto exhausted;
        value = it->kind == ITER_TEXT ? (int64_t)pa_str_char_at(text, i) : pa_bytes_at(text, i);
    }
    if (it->own == ITER_BOX_FLOAT) value = pa_dynamic_scalar(value, 1);
    else if (it->kind != ITER_TEXT) pa_own_inc(it->own, value);
    ++it->index;
    p[0] = 1;
    p[3] = value;
    return;
exhausted:
    p[1] = 1;
    iter_release(frame);
}

void* pa_builtin_iter(void* source, int64_t kind, int64_t own) {
    if (kind == ITER_DYNAMIC) {
        int64_t word = (int64_t)(uintptr_t)source;
        if (pa_nanbox_is_ptr(word)) word = pa_nanbox_untag_ptr(word);
        if (!pa_unknown_is_heap(word)) pa_raise_c("TypeError", "object is not iterable");
        source = (void*)(uintptr_t)word;
        PyAdamasRc* header = (PyAdamasRc*)source - 1;
        switch (header->kind) {
            case PYADAMAS_RC_LIST:
                kind = ITER_SEQ;
                if (((PyAdamasList*)source)->elem_kind == 4) own = ITER_BOX_FLOAT;
                break;
            case PYADAMAS_RC_DICT:
                kind = ITER_KEYS;
                if (((PyAdamasDict*)source)->key_kind == 2) own = ITER_BOX_FLOAT;
                break;
            case PYADAMAS_RC_STR: kind = ITER_TEXT; break;
            case PYADAMAS_RC_RANGE: kind = ITER_RANGE; own = 0; break;
            case PYADAMAS_RC_OBJ_GEN:
                if (((int64_t*)source)[4] == (int64_t)iter_resume && ((PaBuiltinIter*)source)->own != ITER_RAW_FLOAT) {
                    pa_rc_inc(source);
                    return source;
                }
                pa_raise_c("TypeError", "unknown iterator representation");
            default: pa_raise_c("TypeError", "object is not iterable");
        }
    }
    PaBuiltinIter* it = pa_gen_new(sizeof(*it) / 8 - PYADAMAS_GEN_HEADER,
        (int64_t)iter_resume, (int64_t)iter_release, 0);
    pa_rc_inc(source);
    it->source = (int64_t)(uintptr_t)source;
    it->kind = kind;
    it->own = own;
    it->index = 0;
    if (kind == ITER_KEYS || kind == ITER_SET) {
        it->length = ((PyAdamasDict*)source)->len;
        it->version = pa_dict_version(source);
    }
    return it;
}

/* Object-typed __iter__ results enter pa_any_iter_list. Only consume
   frames whose element representation was recorded by pa_builtin_iter. */
PyAdamasList* pa_builtin_iter_list(void* frame) {
    PaBuiltinIter* it = frame;
    if (it->header[4] != (int64_t)iter_resume)
        pa_raise_c("TypeError", "unknown iterator representation");
    PyAdamasList* out = pa_list_new(0, 2);
    pa_rc_temp(out);
    for (;;) {
        int64_t ok;
        int64_t value = pa_gen_next_opt(frame, &ok);
        if (!ok) break;
        if (it->own == ITER_RAW_FLOAT) {
            double d;
            memcpy(&d, &value, sizeof d);
            value = pa_any_from_f64(d);
        }
        pa_list_append(out, value, 2);
    }
    pa_rc_temp_take(out);
    return out;
}

static int64_t iter_none(void) {
    return pa_dyn_none();
}

/* Default is evaluated by the caller, even if the iterator yields. */
int64_t pa_next_default(void* g, int64_t fallback, int64_t own, int64_t box) {
    int64_t ok;
    int64_t v = pa_gen_next_opt(g, &ok);
    if (!ok) {
        if (kernel_rt_next_default_none(box)) return iter_none();
        pa_own_inc(own, fallback);
        return fallback;
    }
    return pa_dynamic_scalar(v, box);
}

/* Shared by numeric dict.get, next and anext. Input is a machine word,
   not a double argument. Keep the historic bit 4 for old callers. */
int64_t pa_dynamic_scalar(int64_t v, int64_t box) {
    int64_t act = kernel_rt_dynamic_scalar_action(v, box);
    if (act == 4) return pa_dyn_none();
    if (act == 3) return pa_any_box_int(0);
    if (act == 2) return pa_dyn_bool(v != 0);
    if (act == 1) {
        double d;
        memcpy(&d, &v, sizeof d);
        return pa_any_from_f64(d);
    }
    return v;
}

void pa_check_seq_send(int64_t sent) {
    int64_t* p = pa_gen_owner;
    if ((p && !p[6] && p[9]) || !pa_any_is_none(sent))
        pa_raise_c("AttributeError", "iterator has no send method");
}

int64_t pa_gen_next(void* g) {
    int done = 0;
    int64_t v = pilot_gen_run(g, pa_dyn_none(), &done);
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* For-loop step: set ok=0 on exhaustion instead of raising. */
int64_t pa_gen_next_opt(void* g, int64_t* ok) {
    int done = 0;
    int64_t v = pilot_gen_run(g, pa_dyn_none(), &done);
    if (ok) *ok = done ? 0 : 1;
    return v;
}

int64_t pa_gen_send(void* g, int64_t sent, int64_t non_none) {
    if (!g) pa_raise_c("TypeError", "'send' expects a generator");
    /* Unstarted generators only accept send(None). non_none comes from the call site
           static type so send(0) is distinguishable from send(None) under unknown representation. */
    int64_t* p = (int64_t*)g;
    gen_check_idle(p);
    if (!p[1] && p[0] == 0 && (non_none || !pa_any_is_none(sent)))
        pa_raise_c("TypeError", "can't send non-None value to a just-started generator");
    int done = 0;
    /* Synchronous frames do not have an awaitable. Preserve explicit
       send(0) across resume without changing the sent machine word. */
    if (!p[6]) p[9] = non_none;
    int64_t v = pilot_gen_run(g, sent, &done);
    if (!p[6]) p[9] = 0;
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* yield from step: set ok=0 on completion; reject non-generator values with TypeError. */
int64_t pa_gen_send_opt(void* g, int64_t sent, int64_t* ok) {
    if (!g) pa_raise_c("TypeError", "'yield from' expects an iterable");
    PyAdamasRc* h = (PyAdamasRc*)g - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_GEN ||
        h->size < (int64_t)PYADAMAS_GEN_HEADER * 8 || kernel_rt_gen_is_await_magic(*(int64_t*)g))
        pa_raise_c("TypeError", "'yield from' expects a generator");
    int done = 0;
    int64_t v = pilot_gen_run(g, sent, &done);
    if (ok) *ok = done ? 0 : 1;
    if (done) {
        // Subgenerator finished: transfer its return value from out to caller.
        int64_t* p = (int64_t*)g;
        int64_t rv = p[3];
        p[3] = 0;
        return rv;
    }
    return v;
}

/* Verify generator frame for throw / yield from forwarding. */
static int64_t* gen_frame_or_raise(void* g, const char* what) {
    if (!g) pa_raise_c("TypeError", what);
    PyAdamasRc* h = (PyAdamasRc*)g - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_GEN ||
        h->size < (int64_t)PYADAMAS_GEN_HEADER * 8 || kernel_rt_gen_is_await_magic(*(int64_t*)g))
        pa_raise_c("TypeError", what);
    return (int64_t*)g;
}

/* Inject exc at the current suspension point, or raise directly if already finished. */
int64_t pa_gen_throw(void* g, PyAdamasExcValue* exc) {
    int64_t* p = gen_frame_or_raise(g, "'throw' expects a generator");
    gen_check_idle(p);
    if (!exc) pa_raise_c("TypeError", "throw() expects an exception");
    if (p[1]) pa_raise_value(exc);
    if (p[8]) {
        exc_free((PyAdamasException*)p[8]);
        p[8] = 0;
    }
    p[8] = (int64_t)pa_exc_from_value(exc);
    int done = 0;
    int64_t v = pilot_gen_run(g, pa_dyn_none(), &done);
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* Forward owned PyAdamasException* to delegate; return value on StopIteration or propagate others. */
int64_t pa_gen_throw_opt(void* g, int64_t exc, int64_t* ok) {
    int64_t* p = gen_frame_or_raise(g, "'yield from' expects a generator");
    PyAdamasException* injected = (PyAdamasException*)(uintptr_t)exc;
    if (injected && exc_is_a(injected->type, "GeneratorExit")) {
        /* PEP 380: close the delegate, then raise in the delegating frame.
           The temporary stack also releases the saved exception if close fails. */
        PyAdamasExcValue* saved = pa_exc_value_from_exc(injected);
        pa_rc_temp(saved);
        exc_free(injected);
        pa_gen_close(g);
        pa_exc_reraise_value_if(saved);
    }
    if (p[1]) {
        // Delegate already exhausted: raise at the yield from site.
        PyAdamasException* e = (PyAdamasException*)(uintptr_t)exc;
        if (!e) e = exc_new("RuntimeError", "throw() with no exception");
        exc_free(pending_exc);
        pending_exc = e;
        exc_longjmp();
    }
    if (p[8]) {
        exc_free((PyAdamasException*)p[8]);
        p[8] = 0;
    }
    p[8] = exc;
    int done = 0;
    int64_t v = pilot_gen_run(g, pa_dyn_none(), &done);
    if (ok) *ok = done ? 0 : 1;
    if (done) {
        int64_t rv = p[3];
        p[3] = 0;
        return rv;
    }
    return v;
}

/* Explicit close(): run pending finally/__exit__; release frame slots if cleanup raises. */
void pa_gen_close(void* g) {
    int64_t* p = (int64_t*)g;
    gen_check_idle(p);
    if (!p || p[1]) return;
    void* previous_owner = pa_gen_owner;
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* stack record: never return to freelist */
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_node_depth;
    /* Temporarily clear pa_eh_depth so finally exceptions hit this setjmp handler. */
    int saved_eh_depth = pa_eh_depth;
    pa_eh_depth = 0;
    if (PA_SETJMP(h.env) != 0) {
        pa_gen_set_handler_owner(previous_owner);
        unwind_handlers_to(h.prev);
        pa_gen_release_slots(g);
        pa_rc_cleanup(h.mark);
        p[1] = 2;
        p[5] = 0;
        p[2] = 0;
        p[3] = 0;
        pa_exc_unwind(exc_depth0);
        /* Apply PEP 479 to StopIteration escaping close(). */
        pa_exc_pep479(pending_exc, "generator raised StopIteration");
        pa_eh_depth = saved_eh_depth;
        if (pending_exc && exc_is_a(pending_exc->type, "GeneratorExit")) {
            pa_exc_clear();
            return;
        }
        exc_longjmp();
    }
    p[5] = 1;
    p[1] = 5;
    pa_gen_set_handler_owner(g);
    ((void (*)(void*, int64_t))(uintptr_t)p[4])(g, 0);
    pa_gen_set_handler_owner(previous_owner);
    if (p[1] == 5) p[1] = 0;
    handler_top = h.prev;
    if (pa_exc_node_depth != exc_depth0) pa_exc_unwind(exc_depth0);
    pa_eh_depth = saved_eh_depth;
    if (temp_len != h.mark) pa_rc_cleanup(h.mark);
    if (!p[1]) {
        int64_t yielded = p[3];
        p[3] = p[5] = 0;
        pa_rc_dec_unknown(yielded);
        pa_raise_c("RuntimeError", "generator ignored GeneratorExit");
    }
    pa_gen_release_slots(g);
    p[1] = 1;
    p[5] = 0;
    p[2] = 0;
}

int64_t pa_gen_close_value(void* g) {
    int64_t* p = g;
    gen_check_idle(p);
    if (!p || p[1]) return iter_none();
    pa_gen_close(g);
    int64_t result = p[3];
    p[3] = 0;
    return p[0] == -1 ? result : iter_none();
}

/* RC-drop cleanup: like close(), but swallows exceptions raised during cleanup (CPython semantics). */
void pa_gen_finalize(void* g) {
    int64_t* p = (int64_t*)g;
    if (!p || p[1] || !p[4]) return;
    void* previous_owner = pa_gen_owner;
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* stack record: never return to freelist */
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_node_depth;
    if (PA_SETJMP(h.env) == 0) {
        p[5] = 1;
        pa_gen_set_handler_owner(g);
        ((void (*)(void*, int64_t))(uintptr_t)p[4])(g, 0);
    } else {
        pa_exc_clear();
    }
    pa_gen_set_handler_owner(previous_owner);
    if (pa_exc_node_depth != exc_depth0) pa_exc_unwind(exc_depth0);
    unwind_handlers_to(h.prev);
    if (temp_len != h.mark) pa_rc_cleanup(h.mark);
    /* No-op if normal exit already released slots; catches exceptions during cleanup. */
    pa_gen_release_slots(g);
    p[1] = 1;
    p[5] = 0;
    p[2] = 0;
}


/* Fixed 4096-entry open-addressing side table mapping resume PC -> gcrel callback (no malloc). */
#define GEN_REL_TBL_CAP 4096
struct PaGenRelSlot { void* resume; void (*release)(void*); };
static struct PaGenRelSlot gen_rel_tbl[GEN_REL_TBL_CAP];
static int64_t gen_rel_count;
static void gen_rel_register(void* resume, void (*release)(void*)) {
    if (!resume || !release) return;
    uint64_t idx = ((uintptr_t)resume >> 4) & (GEN_REL_TBL_CAP - 1);
    for (int64_t probe = 0; probe < GEN_REL_TBL_CAP; ++probe) {
        struct PaGenRelSlot* e = &gen_rel_tbl[idx];
        if (e->resume == NULL) { e->resume = resume; e->release = release; ++gen_rel_count; return; }
        if (e->resume == resume) return;  /* idempotent for same resume PC */
        idx = (idx + 1) & (GEN_REL_TBL_CAP - 1);
    }
    panic_c("generator release table full (4096)");
}
static void (*gen_rel_find(void* resume))(void*) {
    if (!resume) return NULL;
    uint64_t idx = ((uintptr_t)resume >> 4) & (GEN_REL_TBL_CAP - 1);
    for (int64_t probe = 0; probe < GEN_REL_TBL_CAP; ++probe) {
        if (gen_rel_tbl[idx].resume == NULL) return NULL;
        if (gen_rel_tbl[idx].resume == resume) return gen_rel_tbl[idx].release;
        idx = (idx + 1) & (GEN_REL_TBL_CAP - 1);
    }
    return NULL;
}
void pa_gen_release_indirect(void* p) {
    int64_t* g = (int64_t*)p;
    void (*rel)(void*) = gen_rel_find((void*)(uintptr_t)g[4]);
    if (!rel) panic_c("generator release: resume not registered");
    rel(p);
}
void pa_gen_release_report(void) {
    const char* e = getenv("PYADAMAS_GEN_TBL_STATS");
    if (e && *e && e[0] != '0')
        fprintf(stderr, "[gen-tbl] entries=%lld cap=%d\n", (long long)gen_rel_count, GEN_REL_TBL_CAP);
}

MARK(pa_builtin_iter);
MARK(pa_builtin_iter_list);
MARK(pa_check_seq_send);
MARK(pa_dynamic_scalar);
MARK(pa_exc_generator_error);
MARK(pa_exc_pep479);
MARK(pa_gen_close);
MARK(pa_gen_close_value);
MARK(pa_gen_finalize);
MARK(pa_gen_new);
MARK(pa_gen_next);
MARK(pa_gen_next_opt);
MARK(pa_gen_release_indirect);
MARK(pa_gen_release_report);
MARK(pa_gen_release_slots);
MARK(pa_gen_send);
MARK(pa_gen_send_opt);
MARK(pa_gen_throw);
MARK(pa_gen_throw_opt);
MARK(pa_next_default);
