// rt_exc.c - exception objects and handler stack unwinding
#include "rt_internal.h"

extern int64_t kernel_rt_exc_cstr_eq(const uint8_t* a, const uint8_t* b);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

PA_MT_TLS PyAdamasHandler* handler_top;
PA_MT_TLS PyAdamasFrame* pa_frame_top;
PA_MT_TLS PyAdamasException* pending_exc;
PA_MT_TLS PyAdamasException* current_exc;
PA_MT_TLS PyAdamasExcSave* exc_save_top;
PA_MT_TLS void* current_exc_inst;          /* rich exception instance, RC-owned */
PA_MT_TLS PyAdamasList* pending_exc_args;  /* optional multi-arg tuple, RC-owned */
PA_MT_TLS int pa_eh_depth;
PA_MT_TLS int64_t pa_exc_node_depth;
void* pa_gen_owner;
void* pa_stack_floor = 0;

/* Handler records are malloc-allocated outside RC/GC; skipped frames release
   their locals via pa_frame_unwind. */

/* Root partially constructed exception values on the temp stack because
   subsequent allocations (e.g. args list) can trigger a major GC. */
static void exc_construct_begin(void* p) { pa_rc_temp(p); }
static void exc_construct_end(void* p) { pa_rc_temp_take(p); }

/* Intrusive root list for all materialized exception values, since unwind
   records may live in futures, suspended frames, or unwind wrappers. */
static PA_MT_TLS PyAdamasException* exc_value_roots;

static void exc_bind_value(PyAdamasException* e, PyAdamasExcValue* v) {
    pa_rc_inc(v);
    pa_gc_insert_barrier((int64_t)(uintptr_t)v);
    e->value = v;
    e->value_link = &exc_value_roots;
    e->value_next = exc_value_roots;
    if (e->value_next) e->value_next->value_link = &e->value_next;
    exc_value_roots = e;
}

static void exc_drop_value(PyAdamasException* e) {
    PyAdamasExcValue* v = e->value;
    if (!v) return;
    *e->value_link = e->value_next;
    if (e->value_next) e->value_next->value_link = e->value_link;
    e->value = NULL;
    pa_rc_dec(v);
}

/* Detach all rooted exception values before whole-heap shutdown sweep. */
void pa_exc_detach_values(void) {
    while (exc_value_roots) exc_drop_value(exc_value_roots);
}

/* Unwind frames strictly above target; clear each slot before dec so
   reentrant destructors cannot double-release. */
void pa_frame_unwind(PyAdamasFrame* target) {
    for (PyAdamasFrame* f = pa_frame_top; f && f != target; f = f->prev) {
        for (int64_t i = 0; i < f->n; ++i) {
            /* Slot tag bits: PA_FRAME_UNKNOWN may hold non-heap words;
               PA_FRAME_SCAN_ONLY is borrowed for GC scanning only. */
            uintptr_t addr = (uintptr_t)f->slots[i];
            if (addr & PA_FRAME_SCAN_ONLY) continue;
            int unknown = (int)(addr & PA_FRAME_UNKNOWN);
            int64_t* p = (int64_t*)(addr & ~PA_FRAME_FLAGS);
            int64_t v = *p;
            if (!v) continue;
            *p = 0;
            if (unknown) pa_rc_dec_unknown(v);
            else pa_rc_dec((void*)(uintptr_t)v);
        }
    }
    pa_frame_top = target;
}


void exc_free(PyAdamasException* e) {
    if (!e) return;
    exc_drop_value(e);
    pa_exc_trace_free(e);
    pa_trace_free(e->trace);
    pa_trace_free(e->phys);
    pa_trace_free(e->phys_extra);
    free(e->type);
    free(e->message);
    free(e);
}

static PyAdamasException* exc_new_len(const char* type, size_t tn, const char* msg, size_t mn) {
    PyAdamasException* e = (PyAdamasException*)malloc(sizeof(*e));
    if (!e) panic_c("out of memory");
    *e = (PyAdamasException){.no_args = !msg};
    e->type = (char*)malloc(tn + 1);
    e->message = (char*)malloc(mn + 1);
    if (!e->type || !e->message) panic_c("out of memory");
    if (tn) memcpy(e->type, type, tn);
    if (mn) memcpy(e->message, msg, mn);
    e->type[tn] = e->message[mn] = 0;
    pa_exc_trace_alloc(e);
    return e;
}

PyAdamasException* exc_new(const char* type, const char* msg) {
    /* Empty C messages denote no-arg errors; explicit "" uses exc_new_len. */
    return exc_new_len(type, strlen(type), *msg ? msg : NULL, strlen(msg));
}

PyAdamasException* exc_clone(PyAdamasException* e) {
    if (!e) return NULL;
    PyAdamasException* c = exc_new(e->type, e->message);
    c->no_args = e->no_args;
    c->translated = e->translated;
    if (e->value) exc_bind_value(c, e->value);
    c->trace = pa_trace_clone(e->trace);
    c->phys = pa_trace_clone(e->phys);
    c->phys_extra = pa_trace_clone(e->phys_extra);
    c->handler_cfa = 0;  /* clone starts a new throw context */
    return c;
}

/* Custom exception inheritance table (process lifetime). */
typedef struct ExcReg {
    char* child;
    char* parent;
    struct ExcReg* next;
} ExcReg;

static ExcReg* exc_regs;

void pa_exc_register(PyAdamasStr* child, PyAdamasStr* parent) {
    if (!child || !parent) return;
    ExcReg* r = (ExcReg*)malloc(sizeof(ExcReg));
    if (!r) panic_c("out of memory");
    r->child = (char*)malloc((size_t)child->len + 1);
    r->parent = (char*)malloc((size_t)parent->len + 1);
    if (!r->child || !r->parent) panic_c("out of memory");
    memcpy(r->child, child->data, (size_t)child->len);
    r->child[child->len] = '\0';
    memcpy(r->parent, parent->data, (size_t)parent->len);
    r->parent[parent->len] = '\0';
    r->next = exc_regs;
    exc_regs = r;
}

/* True for registered custom exception classes (used for class repr). */
int pa_exc_is_registered(const char* name) {
    for (ExcReg* r = exc_regs; r; r = r->next)
        if (strcmp(r->child, name) == 0) return 1;
    return 0;
}

const char* exc_parent(const char* name) {
    for (ExcReg* r = exc_regs; r; r = r->next)
        if (strcmp(r->child, name) == 0) return r->parent;
    static const struct {
        const char* name;
        const char* parent;
    } table[] = {
        {"Exception", "BaseException"},
        {"SystemExit", "BaseException"},
        {"KeyboardInterrupt", "BaseException"},
        {"GeneratorExit", "BaseException"},
        {"CancelledError", "BaseException"},
        {"BaseExceptionGroup", "BaseException"},
        {"ArithmeticError", "Exception"},
        {"AssertionError", "Exception"},
        {"AttributeError", "Exception"},
        {"BufferError", "Exception"},
        {"EOFError", "Exception"},
        {"ImportError", "Exception"},
        {"ModuleNotFoundError", "ImportError"},
        {"LookupError", "Exception"},
        {"IndexError", "LookupError"},
        {"KeyError", "LookupError"},
        {"MemoryError", "Exception"},
        {"NameError", "Exception"},
        {"UnboundLocalError", "NameError"},
        {"QueueEmpty", "Exception"},
        {"QueueFull", "Exception"},
        {"SubprocessError", "Exception"},
        {"TimeoutExpired", "SubprocessError"},
        {"CalledProcessError", "SubprocessError"},
        {"OSError", "Exception"},
        {"IOError", "OSError"},
        {"EnvironmentError", "OSError"},
        {"WindowsError", "OSError"},
        {"FileNotFoundError", "OSError"},
        {"FileExistsError", "OSError"},
        {"IsADirectoryError", "OSError"},
        {"NotADirectoryError", "OSError"},
        {"PermissionError", "OSError"},
        {"TimeoutError", "OSError"},
        {"BlockingIOError", "OSError"},
        {"ChildProcessError", "OSError"},
        {"ConnectionError", "OSError"},
        {"BrokenPipeError", "ConnectionError"},
        {"ConnectionAbortedError", "ConnectionError"},
        {"ConnectionRefusedError", "ConnectionError"},
        {"ConnectionResetError", "ConnectionError"},
        {"InterruptedError", "OSError"},
        {"ProcessLookupError", "OSError"},
        {"ReferenceError", "Exception"},
        {"RuntimeError", "Exception"},
        {"NotImplementedError", "RuntimeError"},
        {"RecursionError", "RuntimeError"},
        {"StopIteration", "Exception"},
        {"StopAsyncIteration", "Exception"},
        {"SyntaxError", "Exception"},
        {"IndentationError", "SyntaxError"},
        {"TabError", "IndentationError"},
        {"SystemError", "Exception"},
        {"TypeError", "Exception"},
        {"ValueError", "Exception"},
        {"UnicodeError", "ValueError"},
        {"UnicodeDecodeError", "UnicodeError"},
        {"UnicodeEncodeError", "UnicodeError"},
        {"UnicodeTranslateError", "UnicodeError"},
        {"FloatingPointError", "ArithmeticError"},
        {"OverflowError", "ArithmeticError"},
        {"ZeroDivisionError", "ArithmeticError"},
        {"Warning", "Exception"},
        {"DeprecationWarning", "Warning"},
        {"UserWarning", "Warning"},
        {"RuntimeWarning", "Warning"},
        {"FutureWarning", "Warning"},
        {"PendingDeprecationWarning", "Warning"},
        {"ResourceWarning", "Warning"},
        {"SyntaxWarning", "Warning"},
        {"BytesWarning", "Warning"},
        {"ImportWarning", "Warning"},
        {"UnicodeWarning", "Warning"},
        {"EncodingWarning", "Warning"},
        {"ExceptionGroup", "Exception"},
    };
    for (size_t i = 0; i < sizeof(table) / sizeof(table[0]); ++i)
        if (strcmp(table[i].name, name) == 0) return table[i].parent;
    /* Unknown names default to subclasses of Exception as a fallback. */
    if (strcmp(name, "BaseException") == 0) return NULL;
    return "Exception";
}

int exc_is_a(const char* child, const char* want) {
    const char* fast = child;
    while (child) {
        if (kernel_rt_exc_cstr_eq((const uint8_t*)child,
                                 (const uint8_t*)want)) return 1;
        child = exc_parent(child);
        if (fast) fast = exc_parent(fast);
        if (fast) fast = exc_parent(fast);
        if (child && fast && strcmp(child, fast) == 0) return 0;
    }
    return 0;
}

void exc_print_uncaught(PyAdamasException* e) {
    pa_print_lock();   /* share output lock with print to avoid torn lines */
    fflush(stdout);
    pa_print_traceback();
    pa_trace_print(e);
    if (e->message[0])
        fprintf(stderr, "pyadamas: uncaught %s: %s\n", e->type, e->message);
    else
        fprintf(stderr, "pyadamas: uncaught %s\n", e->type);
    pa_print_unlock();
    fflush(stdout);
    fflush(stderr);
}

/* Nesting depth of --zero-cost-exc protected regions. */

void pa_eh_enter(void) { ++pa_eh_depth; }
void pa_eh_leave(void) {
    /* Same-frame direct jumps can bypass exc_longjmp and pa_eh_throw. */
    if (__builtin_expect(pending_exc != NULL, 0)) pa_exc_unwind_handled();
    if (pa_eh_depth > 0) --pa_eh_depth;
}

_Noreturn void exc_longjmp(void) {
    /* Raising from __del__ aborts immediately (like std::terminate): state
       may already be torn down and propagating across arbitrary RC-zero sites
       is unsound. */
    if (pa_in_user_del) {
        fflush(stdout);
        fputs("pyadamas: fatal: exception raised inside __del__ \n"
              "  (a destructor must not raise: it runs at an unpredictable point "
              "and its failure cannot be reported reliably)\n",
              stderr);
        fflush(stderr);
        abort();
    }
    /* pa_eh_depth is inherited dynamically across calls. Route to longjmp if
       the innermost setjmp handler was pushed at the current depth (meaning
       this frame owns the active zero-cost try depth); otherwise unwind via
       _Unwind so an outer zero-cost try is not bypassed. */
    const int own_depth =
        (handler_top && handler_top->eh_depth_at_push == (int64_t)pa_eh_depth);
    if (pa_eh_depth > 0 && !own_depth) {
        (void)pa_eh_throw(pending_exc);
        exc_print_uncaught(pending_exc);
        /* Release wrapper and exception before exit to keep LeakSanitizer clean. */
        pa_eh_done();
        pa_exc_clear();
        exit(1);
    }
    if (!handler_top) {
        exc_print_uncaught(pending_exc);
        pa_exc_clear();
        exit(1);
    }
    pa_exc_unwind_handled();
    pa_frame_unwind(handler_top->frame);
    /* Must pair with _setjmp in generated code (signal mask mismatch is UB). */
    PA_LONGJMP(handler_top->env, 1);
}

/* Freelist avoids malloc/free on every hot-loop try entry. */
static PyAdamasHandler* handler_freelist = NULL;

typedef struct SuspendedNode {
    PyAdamasHandler* h;
    struct SuspendedNode* next;
} SuspendedNode;

static SuspendedNode* suspended_head;
static SuspendedNode* suspended_pool;

/* Scan by pointer identity rather than checking suspend_owner, which may
   already be cleared if h was recycled via the freelist. */
static void unsuspend(PyAdamasHandler* h) {
    SuspendedNode** pp = &suspended_head;
    while (*pp) {
        SuspendedNode* n = *pp;
        if (n->h == h) {
            *pp = n->next;
            n->next = suspended_pool;
            suspended_pool = n;
            return;
        }
        pp = &n->next;
    }
    h->suspend_owner = NULL;
}

static void handler_release(PyAdamasHandler* h) {
    h->prev = handler_freelist;
    handler_freelist = h;
}


#if defined(_WIN32)
/* Custom Win64 setjmp/longjmp: msvcrt longjmp runs SEH unwinding, which fails
   over generated functions lacking .pdata/.xdata. Saves only GPRs, rsp, and
   return address (layout: 0 rsp, 8 rbx, 16 rbp, 24 rdi, 32 rsi, 40 r12,
   48 r13, 56 r14, 64 r15, 72 retaddr). xmm6-15 are intentionally omitted
   because float-slot hoisting occurs only in call-free functions (try blocks
   always contain calls) and restoring xmm conflicts with live FP temps. */
__asm__(
    ".text\n"
    ".globl pa_win_setjmp\n"
    "pa_win_setjmp:\n"
    "\tleaq 8(%rsp), %rax\n"
    "\tmovq %rax, 0(%rcx)\n"
    "\tmovq %rbx, 8(%rcx)\n"
    "\tmovq %rbp, 16(%rcx)\n"
    "\tmovq %rdi, 24(%rcx)\n"
    "\tmovq %rsi, 32(%rcx)\n"
    "\tmovq %r12, 40(%rcx)\n"
    "\tmovq %r13, 48(%rcx)\n"
    "\tmovq %r14, 56(%rcx)\n"
    "\tmovq %r15, 64(%rcx)\n"
    "\tmovq (%rsp), %rax\n"
    "\tmovq %rax, 72(%rcx)\n"
    "\txorl %eax, %eax\n"
    "\tret\n");

__asm__(
    ".text\n"
    ".globl pa_win_longjmp\n"
    "pa_win_longjmp:\n"
    "\tmovq 72(%rcx), %r10\n"
    "\tmovq 0(%rcx), %rsp\n"
    "\tmovq 8(%rcx), %rbx\n"
    "\tmovq 16(%rcx), %rbp\n"
    "\tmovq 24(%rcx), %rdi\n"
    "\tmovq 32(%rcx), %rsi\n"
    "\tmovq 40(%rcx), %r12\n"
    "\tmovq 48(%rcx), %r13\n"
    "\tmovq 56(%rcx), %r14\n"
    "\tmovq 64(%rcx), %r15\n"
    "\tmovl %edx, %eax\n"
    "\ttestl %eax, %eax\n"
    "\tjne 1f\n"
    "\tmovl $1, %eax\n"
    "1:\tjmp *%r10\n");
#endif

void* pa_handler_push(void) {
    PyAdamasHandler* h;
    if (handler_freelist) {
        h = handler_freelist;
        handler_freelist = h->prev;
    } else {
        h = (PyAdamasHandler*)malloc(sizeof(PyAdamasHandler));
        if (!h) panic_c("out of memory");
    }
    h->heap_alloc = 1;
    h->prev = handler_top;
    h->mark = pa_rc_mark();
    h->eh_depth_at_push = pa_eh_depth;
    h->frame = pa_frame_top;
    h->suspend_owner = NULL;
    handler_top = h;
    return h;
}

void pa_handler_leave(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (handler_top != h) panic_c("handler stack corrupted on leave");
    handler_top = h->prev;
    pa_rc_cleanup(h->mark);
    unsuspend(h);
    handler_release(h);
}

/* Early exit (return/break/continue): pop only the record so the enclosing
   watermark cleans up return-value temps. */
void pa_handler_discard(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (handler_top != h) panic_c("handler stack corrupted on discard");
    handler_top = h->prev;
    unsuspend(h);
    handler_release(h);
}

/* Generator currently being resumed; tags suspended handlers for cleanup. */

/* Return all suspended handler records owned by generator g to the freelist.
   Records stay valid while suspended because frame slots hold their address
   for rearm. */


void pa_gen_release_handlers(void* g) {
    if (!g) return;
    SuspendedNode** pp = &suspended_head;
    while (*pp) {
        SuspendedNode* n = *pp;
        if (n->h->suspend_owner != g) {
            pp = &n->next;
            continue;
        }
        *pp = n->next;
        n->h->suspend_owner = NULL;
        handler_release(n->h);
        n->next = suspended_pool;
        suspended_pool = n;
    }
}


void pa_handler_suspend(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (handler_top != h) panic_c("handler stack corrupted on suspend");
    handler_top = h->prev;

    /* Always record suspended handlers; when pa_gen_owner is NULL, attach to
       the sentinel owner so pa_exc_shutdown reclaims them. */
    h->suspend_owner = pa_gen_owner ? pa_gen_owner : (void*)&handler_top;
    {
        SuspendedNode* n = suspended_pool;
        if (n)
            suspended_pool = n->next;
        else {
            n = (SuspendedNode*)malloc(sizeof(SuspendedNode));
            if (!n) panic_c("out of memory");
        }
        n->h = h;
        n->next = suspended_head;
        suspended_head = n;
    }
}

void pa_handler_rearm(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    unsuspend(h);
    h->prev = handler_top;
    h->mark = pa_rc_mark();
    h->eh_depth_at_push = pa_eh_depth;
    h->frame = pa_frame_top;
    handler_top = h;
}

void pa_handler_discard_record(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (!h) return;
    unsuspend(h);
    if (h->heap_alloc) handler_release(h);
}

void pa_handler_free(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (!h) return;
    for (PyAdamasHandler* q = handler_top; q; q = q->prev)
        if (q == h) return;
    unsuspend(h);
    /* Only heap-allocated records enter the freelist; stack records vanish on return. */
    if (h->heap_alloc) handler_release(h);
}

int64_t pa_exc_matches(PyAdamasStr* want) {
    if (!pending_exc) return 0;
    char name[128];
    int64_t n = want->len;
    if (n < 0 || n >= (int64_t)sizeof(name)) return 0;
    memcpy(name, want->data, (size_t)n);
    name[n] = '\0';
    return exc_is_a(pending_exc->type, name) ? 1 : 0;
}

/* Active except/cleanup scopes; popped only when a new exception leaves the
   enclosing handler boundary so bare raise keeps its outer target. */
static PA_MT_TLS PyAdamasExcSave* exc_payload_roots;

void pa_exc_mark_saved(void) {
    /* TLS side slots are scanned with the current M rather than as globals. */
    gc_mark((uintptr_t)current_exc_inst);
    gc_mark((uintptr_t)pending_exc_args);
    for (PyAdamasExcSave* s = exc_payload_roots; s; s = s->root_next) {
        gc_mark((uintptr_t)s->inst);
        gc_mark((uintptr_t)s->args);
    }
    for (PyAdamasException* e = exc_value_roots; e; e = e->value_next)
        gc_mark((uintptr_t)e->value);
    if (pa_eh_current) pa_eh_mark_payload();
}

static void exc_begin_scope(void) {
    PyAdamasExcSave* s = (PyAdamasExcSave*)malloc(sizeof(*s));
    if (!s) panic_c("out of memory");
    s->prev = current_exc;
    s->up = exc_save_top;
    s->handler = handler_top;
    s->eh_depth = pa_eh_depth;
    s->inst = current_exc_inst;
    s->args = pending_exc_args;
    current_exc_inst = NULL;
    pending_exc_args = NULL;
    if (s->inst || s->args) {
        s->root_next = exc_payload_roots;
        exc_payload_roots = s;
    }
    exc_save_top = s;
    current_exc = pending_exc;
    pending_exc = NULL;
    pa_trace_commit(current_exc);
}

static void exc_free_scope(PyAdamasExcSave* s) {
    if (s->inst || s->args) {
        PyAdamasExcSave** p = &exc_payload_roots;
        while (*p && *p != s) p = &(*p)->root_next;
        if (*p) *p = s->root_next;
        if (s->inst) pa_rc_dec(s->inst);
        if (s->args) pa_rc_dec(s->args);
    }
    free(s);
}

PyAdamasStr* pa_exc_accept(void) {
    exc_begin_scope();
    const char* msg = current_exc ? current_exc->message : "";
    return str_new(msg, (int64_t)strlen(msg));
}

void pa_exc_done(void) {
    PyAdamasExcSave* s = exc_save_top;
    if (!s) return;
    PyAdamasException* done = current_exc;
    current_exc = s->prev;
    exc_save_top = s->up;
    exc_free(done);
    exc_free_scope(s);
}

/* Unwind all handled scopes at the current handler/EH boundary. */
void pa_exc_unwind_handled(void) {
    while (exc_save_top && exc_save_top->handler == handler_top &&
           exc_save_top->eh_depth == pa_eh_depth)
        pa_exc_done();
}

/* Saved exception context stack across generator/coroutine suspensions. */
typedef struct PyAdamasExcNode {
    PyAdamasException* cur;
    PyAdamasExcSave* top;
    struct PyAdamasExcNode* prev;
} PyAdamasExcNode;

static PA_MT_TLS PyAdamasExcNode* exc_node_top;

int64_t pa_exc_depth(void) { return pa_exc_node_depth; }

void pa_exc_ctx_save(void** top, int64_t* depth) {
    *top = (void*)exc_node_top;
    *depth = pa_exc_node_depth;
}
void pa_exc_ctx_load(void* top, int64_t depth) {
    exc_node_top = (PyAdamasExcNode*)top;
    pa_exc_node_depth = depth;
}

int64_t pa_exc_enter(int64_t* cur, int64_t* top) {
    PyAdamasException* gc = (PyAdamasException*)(uintptr_t)*cur;
    PyAdamasExcSave* gt = (PyAdamasExcSave*)(uintptr_t)*top;
    if (gc) pa_exc_trace_move(gc, "enter", (void*)cur);
    if (current_exc || exc_save_top || gc || gt) {
        PyAdamasExcNode* n = (PyAdamasExcNode*)malloc(sizeof(PyAdamasExcNode));
        if (!n) panic_c("out of memory");
        n->cur = current_exc;
        n->top = exc_save_top;
        n->prev = exc_node_top;
        exc_node_top = n;
        ++pa_exc_node_depth;
    }
    current_exc = gc;
    exc_save_top = gt;
    *cur = 0;
    *top = 0;
    return pa_exc_node_depth;
}

void pa_exc_free_save_chain(PyAdamasExcSave* s) {
    while (s) {
        PyAdamasExcSave* nx = s->up;
        exc_free(s->prev);
        exc_free_scope(s);
        s = nx;
    }
}

void pa_exc_leave(int64_t* cur, int64_t* top, int64_t token) {
    if (current_exc) pa_exc_trace_move(current_exc, "leave", (void*)cur);
    *cur = (int64_t)(uintptr_t)current_exc;
    *top = (int64_t)(uintptr_t)exc_save_top;
    int64_t before = pa_exc_node_depth;
    while (pa_exc_node_depth > token && exc_node_top) {
        PyAdamasExcNode* n = exc_node_top;
        exc_node_top = n->prev;
        --pa_exc_node_depth;
        if (exc_save_top && exc_save_top != n->top) pa_exc_free_save_chain(exc_save_top);
        exc_free(current_exc);
        current_exc = n->cur;
        exc_save_top = n->top;
        free(n);
    }
    if (before == token) {
        current_exc = NULL;
        exc_save_top = NULL;
    }
}

void pa_exc_unwind(int64_t depth) {
    while (pa_exc_node_depth > depth && exc_node_top) {
        PyAdamasExcNode* n = exc_node_top;
        exc_node_top = n->prev;
        --pa_exc_node_depth;
        if (exc_save_top && exc_save_top != n->top) pa_exc_free_save_chain(exc_save_top);
        exc_free(current_exc);
        current_exc = n->cur;
        exc_save_top = n->top;
        free(n);
    }
}

void pa_exc_clear(void) {
    PyAdamasException* e = pending_exc;
    pending_exc = NULL;
    exc_free(e);
    if (pending_exc_args) { pa_rc_dec(pending_exc_args); pending_exc_args = NULL; }
    /* Clear side slot before dec because __del__ may reenter. */
    if (current_exc_inst) {
        void* inst = current_exc_inst;
        current_exc_inst = NULL;
        pa_rc_dec(inst);
    }
}

PyAdamasStr* pa_exc_type_name(void) {
    const char* t = pending_exc ? pending_exc->type : "";
    return str_new(t, (int64_t)strlen(t));
}

PyAdamasStr* pa_exc_value_type_name(PyAdamasExcValue* v) {
    const char* t = v ? v->type : "";
    /* __name__ is a display name; matching retains the qualified key. */
    const char* dot = strrchr(t, '.');
    if (dot) t = dot + 1;
    return str_new(t, (int64_t)strlen(t));
}


PyAdamasStr* pa_exc_message(void) {
    const char* m = pending_exc ? pending_exc->message : "";
    return str_new(m, (int64_t)strlen(m));
}

/* Attach the active exception only on a fresh raise, never on a bare
   rethrow. Both records root their cached values across materialization. */
static void exc_chain_current(PyAdamasException* raised) {
    if (!current_exc || current_exc == raised) return;
    PyAdamasExcValue* prev = pa_exc_value_from_exc(current_exc);
    PyAdamasExcValue* value = pa_exc_value_from_exc(raised);
    if (prev != value && value->context != prev) {
        /* Reusing an exception can close a context cycle. Cut the back
           edge first; explicit cause links are independent. */
        for (PyAdamasExcValue* p = prev; p; p = p->context) {
            if (p->context == value) {
                p->context = NULL;
                pa_rc_dec(value);
                break;
            }
        }
        PyAdamasExcValue* old = value->context;
        pa_rc_inc(prev);
        pa_gc_insert_barrier((int64_t)(uintptr_t)prev);
        value->context = prev;
        if (old) pa_rc_dec(old);
    }
    pa_rc_dec(value);
    pa_rc_dec(prev);
}


/* An awaited failure can arrive after the original handler resumed. Do
   not replace a more specific context already set by the child. */
void pa_exc_chain_injected(PyAdamasException* raised) {
    if (!raised->value || !raised->value->context) exc_chain_current(raised);
}

/* Explicit None is distinct from the omitted-from ABI value (zero). */
int64_t pa_exc_explicit_cause(int64_t cause) {
    if (!cause) return 1;
    if (pa_nanbox_is_ptr(cause)) cause = pa_nanbox_untag_ptr(cause);
    if (!pa_unknown_is_heap(cause) ||
        ((PyAdamasRc*)(uintptr_t)cause - 1)->kind != PYADAMAS_RC_OBJ_EXCVALUE)
        pa_raise_c("TypeError", "exception causes must derive from BaseException");
    return cause;
}

/* Shares prep with zero-cost same-frame direct jumps; NULL means omitted. */
PyAdamasException* pa_raise_prep(PyAdamasStr* type, PyAdamasStr* msg) {
    int64_t n = type ? type->len : 0;
    if (n < 0 || n >= 128) panic_c("exception type name too long");
    pa_exc_clear();
    pending_exc = exc_new_len(type ? type->data : NULL, (size_t)n,
                              msg ? msg->data : NULL, msg ? (size_t)msg->len : 0);
    exc_chain_current(pending_exc);
    pa_trace_capture(pending_exc, PA_CAP_NEW);
    return pending_exc;
}

void pa_raise(PyAdamasStr* type, PyAdamasStr* msg) {
    pa_raise_prep(type, msg);
    exc_longjmp();
}

/* Copies type/msg into the exception, then frees both owned strings before jumping. */
void pa_raise_own(PyAdamasStr* ts, PyAdamasStr* ms) {
    pa_raise_prep(ts, ms);
    if (ts) pa_rc_dec(ts);
    if (ms) pa_rc_dec(ms);
    exc_longjmp();
}
/* Move current_exc when reraising at the same boundary; clone if an inner
   try/except still owns the outer scope. */
void pa_exc_prepare_reraise(void) {
    pa_exc_clear();
    if (!current_exc) {
        pending_exc = exc_new("RuntimeError", "No active exception to reraise");
        pa_trace_capture(pending_exc, PA_CAP_NEW);
        return;
    }
    PyAdamasExcSave* s = exc_save_top;
    if (s && s->handler == handler_top && s->eh_depth == pa_eh_depth) {
        pending_exc = current_exc;
        current_exc = NULL;
    } else {
        pending_exc = exc_clone(current_exc);
    }
    if (s && s->inst) { pa_rc_inc(s->inst); current_exc_inst = s->inst; }
    if (s && s->args) { pa_rc_inc(s->args); pending_exc_args = s->args; }
    pa_trace_capture(pending_exc, PA_CAP_RERAISE);
}

void pa_reraise(void) {
    pa_exc_prepare_reraise();
    exc_longjmp();
}

void pa_exc_reraise(void) {
    if (!pending_exc) panic_c("reraise without a pending exception");
    pa_trace_capture(pending_exc, PA_CAP_RERAISE);
    exc_longjmp();
}

void pa_raise_c(const char* type, const char* msg) {
    pa_exc_clear();
    pending_exc = exc_new(type, msg);
    exc_chain_current(pending_exc);
    pa_trace_capture(pending_exc, PA_CAP_NEW);
    exc_longjmp();
}
/* Stack-overflow guard compared against %rsp in generated prologues.
   Uses VirtualQuery/TEB StackBase on Win64 and RLIMIT_STACK on POSIX with
   a 256 KiB margin before hitting the guard page. */
/* Guard fires only inside the main stack; vthreads use separate stacks with
   their own bounds checks. */
static uintptr_t pa_main_stack_base = 0;
static uintptr_t pa_main_stack_size = 0;
static const size_t pa_stack_margin = (size_t)256 << 10;

#if !defined(_WIN32)
#include <sys/resource.h>
static void __attribute__((constructor)) pa_stack_guard_ctor(void) {
    const uintptr_t here = (uintptr_t)__builtin_frame_address(0);
    size_t size = (size_t)8 << 20;
    struct rlimit rl;
    if (getrlimit(RLIMIT_STACK, &rl) == 0 && rl.rlim_cur != RLIM_INFINITY && rl.rlim_cur > 0 &&
        rl.rlim_cur <= ((size_t)1 << 34))
        size = (size_t)rl.rlim_cur;
    if (size <= pa_stack_margin * 4) return;
    pa_main_stack_base = here;
    pa_main_stack_size = size;
    pa_stack_floor = (void*)(here - size + pa_stack_margin);
}
#else
static void __attribute__((constructor)) pa_stack_guard_ctor(void) {
    MEMORY_BASIC_INFORMATION mbi;
    memset(&mbi, 0, sizeof mbi);
    if (VirtualQuery((LPCVOID)&mbi, &mbi, sizeof mbi) == 0) return;
    const uintptr_t low = (uintptr_t)mbi.AllocationBase;
    uintptr_t high = 0;
    __asm__ volatile("movq %%gs:0x08, %0" : "=r"(high));
    if (high <= low) return;
    const size_t size = (size_t)(high - low);
    if (size <= pa_stack_margin * 2) return;
    pa_main_stack_base = high;
    pa_main_stack_size = size;
    pa_stack_floor = (void*)(low + pa_stack_margin);
}
#endif
void pa_recursion_guard(void) {
    const uintptr_t sp = (uintptr_t)__builtin_frame_address(0);
    if (pa_main_stack_base == 0 || sp > pa_main_stack_base ||
        pa_main_stack_base - sp > pa_main_stack_size)
        return;
    pa_raise_c("RecursionError", "maximum recursion depth exceeded");
}

void exc_value_destroy(void* p) {
    PyAdamasExcValue* v = (PyAdamasExcValue*)p;
    free(v->type);
    free(v->message);
    if (v->args) pa_rc_dec(v->args);
    if (v->cause) pa_rc_dec(v->cause);
    if (v->context) pa_rc_dec(v->context);
    pa_trace_free(v->trace);
    pa_trace_free(v->trace_extra);
}

void exc_value_gc_release(void* p) {
    PyAdamasExcValue* v = (PyAdamasExcValue*)p;
    if (v->args) pa_gc_unref_child(v->args);
    if (v->cause) pa_gc_unref_child(v->cause);
    if (v->context) pa_gc_unref_child(v->context);
}

static PyAdamasExcValue* exc_value_alloc(const char* type, const char* msg) {
    PyAdamasExcValue* v = (PyAdamasExcValue*)rc_alloc((int64_t)sizeof(PyAdamasExcValue),
                                              exc_value_destroy, exc_value_gc_release,
                                              PYADAMAS_RC_OBJ_EXCVALUE);
    v->magic = PYADAMAS_EXCVAL_MAGIC;
    v->type = NULL;
    v->message = NULL;
    v->args = NULL;
    v->cause = NULL;
    v->context = NULL;
    v->suppress_context = false;
    v->trace = NULL;
    v->trace_extra = NULL;
    /* Root v before pa_list_new can trigger a major GC. */
    exc_construct_begin(v);
    size_t tn = strlen(type);
    size_t mn = strlen(msg);
    v->type = (char*)malloc(tn + 1);
    v->message = (char*)malloc(mn + 1);
    if (!v->type || !v->message) panic_c("out of memory");
    memcpy(v->type, type, tn + 1);
    memcpy(v->message, msg, mn + 1);
    v->args = pa_list_new(2, 1);
    exc_construct_end(v);
    return v;
}

PyAdamasExcValue* pa_exc_value_new(PyAdamasStr* type, PyAdamasStr* msg) {
    if (!type) pa_raise_c("TypeError", "exception type must be a string");
    char tn[128];
    int64_t n = type->len;
    if (n < 0 || n >= (int64_t)sizeof(tn)) pa_raise_c("ValueError", "exception type too long");
    memcpy(tn, type->data, (size_t)n);
    tn[n] = '\0';
    PyAdamasExcValue* v = exc_value_alloc(tn, msg ? msg->data : "");
    if (msg) {
        /* args takes its own ref; caller/temp stack still owns msg. */
        pa_rc_inc(msg);
        pa_list_append(v->args, (int64_t)msg, 2);
    }
    return v;
}


static void args_buf_put(char** buf, size_t* cap, size_t* len, const char* p, int64_t n) {
    while (*len + (size_t)n + 1 > *cap) { *cap *= 2; *buf = (char*)realloc(*buf, *cap); }
    memcpy(*buf + *len, p, (size_t)n); *len += (size_t)n; (*buf)[*len] = 0;
}
static char* join_args_cstr(PyAdamasList* args) {
    size_t cap = 64, len = 0;
    char* buf = (char*)malloc(cap);
    if (!buf) panic_c("out of memory");
    buf[0] = 0;
    args_buf_put(&buf, &cap, &len, "(", 1);
    for (int64_t i = 0; i < (args ? args->len : 0); ++i) {
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)args->data[i];
        const char* p = s ? s->data : "";
        int64_t n = s ? s->len : 0;
        if (i) args_buf_put(&buf, &cap, &len, ", ", 2);
        args_buf_put(&buf, &cap, &len, p, n);
    }
    if (args && args->len == 1) args_buf_put(&buf, &cap, &len, ",", 1);
    args_buf_put(&buf, &cap, &len, ")", 1);
    return buf;
}

_Noreturn void pa_raise_args(PyAdamasStr* type, PyAdamasList* args) {
    char tn[128];
    int64_t tn_len = type->len;
    if (tn_len < 0 || tn_len >= (int64_t)sizeof(tn)) panic_c("exception type name too long");
    memcpy(tn, type->data, (size_t)tn_len); tn[tn_len] = '\0';
    char* msg = join_args_cstr(args);
    pa_exc_clear();
    PyAdamasException* e = exc_new(tn, msg);
    free(msg);
    if (args) { pa_rc_inc(args); pending_exc_args = args; }
    pending_exc = e;
    exc_chain_current(e);
    pa_trace_capture(e, PA_CAP_NEW);
    exc_longjmp();
}

PyAdamasExcValue* pa_exc_value_new_args(PyAdamasStr* type, PyAdamasList* args) {
    if (!type) pa_raise_c("TypeError", "exception type must be a string");
    char tn[128];
    int64_t n = type->len;
    if (n < 0 || n >= (int64_t)sizeof(tn)) pa_raise_c("ValueError", "exception type too long");
    memcpy(tn, type->data, (size_t)n); tn[n] = '\0';
    char* msg = join_args_cstr(args);
    PyAdamasExcValue* v = exc_value_alloc(tn, msg);
    free(msg);
    for (int64_t i = 0; i < (args ? args->len : 0); ++i) {
        PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)args->data[i];
        if (!s) continue;
        pa_rc_inc(s);
        pa_list_append(v->args, (int64_t)s, 2);
    }
    return v;
}

/* Returns an owned ref; caches the materialized value on e so repeated bare
   reraises preserve identity. */
PyAdamasExcValue* pa_exc_value_from_exc(PyAdamasException* e) {
    if (!e) return NULL;
    PyAdamasExcValue* v = e->value;
    if (v && !e->translated) {
        pa_rc_inc(v);
    } else {
        v = exc_value_alloc(e->type, e->message);
        if (e->translated && e->value) {
            /* PEP 479: attach original StopIteration as explicit cause. */
            v->cause = e->value;
            v->context = e->value;
            v->suppress_context = true;
            pa_rc_inc(v->context);
            pa_rc_inc(v->cause);
            pa_gc_insert_barrier((int64_t)(uintptr_t)v->cause);
            exc_drop_value(e);
        }
        exc_bind_value(e, v);  /* root before str_new can trigger GC */
        PyAdamasList* args = (e == current_exc && exc_save_top) ? exc_save_top->args
                             : (e == pending_exc ? pending_exc_args : NULL);
        if (args && !e->translated) {
            for (int64_t i = 0; i < args->len; ++i) {
                PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)args->data[i];
                if (!s) continue;
                pa_rc_inc(s);
                pa_list_append(v->args, (int64_t)s, 2);
            }
        } else if (!e->no_args) {
            PyAdamasStr* msg = str_new(e->message, (int64_t)strlen(e->message));
            pa_list_append(v->args, (int64_t)msg, 2);
        }
        e->translated = false;
    }
    if (pa_lang_gaps_rt) {
        /* Unwind record and reusable exception value own separate frame chains. */
        pa_trace_free(v->trace);
        pa_trace_free(v->trace_extra);
        v->trace = pa_trace_clone(e->phys);
        v->trace_extra = pa_trace_clone(e->phys_extra);
    }
    return v;
}

PyAdamasException* pa_exc_from_value(PyAdamasExcValue* v) {
    if (!v || v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    PyAdamasException* e = exc_new(v->type, v->message);
    exc_bind_value(e, v);
    e->phys = v->trace;
    v->trace = NULL;
    e->phys_extra = v->trace_extra;
    v->trace_extra = NULL;
    return e;
}

/* Shared by longjmp and zero-cost direct-jump paths. */
PyAdamasException* pa_raise_value_from_prep(PyAdamasExcValue* v, PyAdamasExcValue* cause) {
    /* cause ABI: 0 omitted (keep existing), 1 explicit None, else borrowed ptr. */
    if ((uintptr_t)cause > 1 && cause->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "exception causes must derive from BaseException");
    pa_exc_clear();
    pending_exc = pa_exc_from_value(v);
    /* The borrowed cause can be v->context itself. Retain it before
       chaining to the new handler releases that previous reference. */
    if (cause) {
        v->suppress_context = true;
        PyAdamasExcValue* next = (uintptr_t)cause == 1 ? NULL : cause;
        PyAdamasExcValue* old = v->cause;
        if (next != old) {
            if (next) {
                pa_rc_inc(next);
                pa_gc_insert_barrier((int64_t)(uintptr_t)next);
            }
            v->cause = next;
            if (old) pa_rc_dec(old);
        }
    }
    exc_chain_current(pending_exc);
    pa_trace_capture(pending_exc, PA_CAP_VALUE);
    return pending_exc;
}

void pa_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause) {
    (void)pa_raise_value_from_prep(v, cause);
    exc_longjmp();
}

void pa_raise_value(PyAdamasExcValue* v) { pa_raise_value_from(v, NULL); }

/* Shared by longjmp and zero-cost direct-jump paths. */
PyAdamasException* pa_raise_instance_prep(void* inst, PyAdamasStr* type) {
    pa_exc_clear();
    if (!inst) {
        pending_exc = exc_new("TypeError", "exception instance is null");
        pa_trace_capture(pending_exc, PA_CAP_NEW);
        return pending_exc;
    }
    char tn[128];
    int64_t n = type ? type->len : 0;
    if (n < 0 || n >= (int64_t)sizeof(tn)) {
        pending_exc = exc_new("ValueError", "exception type too long");
        pa_trace_capture(pending_exc, PA_CAP_NEW);
        return pending_exc;
    }
    if (n > 0) memcpy(tn, type->data, (size_t)n);
    tn[n] = 0;
    pa_rc_inc(inst);
    current_exc_inst = inst;
    pending_exc = exc_new(tn, "");
    pa_trace_capture(pending_exc, PA_CAP_NEW);
    return pending_exc;
}

void pa_raise_instance(void* inst, PyAdamasStr* type) {
    (void)pa_raise_instance_prep(inst, type);
    exc_longjmp();
}

void* pa_exc_accept_instance(void) {
    exc_begin_scope();
    void* inst = exc_save_top->inst;
    if (inst) pa_rc_inc(inst);  /* extra ref for caller; scope retains its own for reraise */
    return inst;
}

/* Save pending exception as a heap value across finally suspension. */
PyAdamasExcValue* pa_exc_take_value(void) {
    PyAdamasExcValue* v = pa_exc_value_from_exc(pending_exc);
    pa_exc_clear();
    return v;
}

void pa_exc_reraise_value_if(PyAdamasExcValue* v) {
    if (!v) return;
    /* Continue the existing unwind without re-capturing the current stack. */
    pa_exc_clear();
    pending_exc = pa_exc_from_value(v);
    exc_longjmp();
}

PyAdamasExcValue* pa_exc_value_cause(PyAdamasExcValue* v) {
    if (!v || v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    return v->cause;
}

PyAdamasExcValue* pa_exc_value_context(PyAdamasExcValue* v) {
    if (!v || v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    return v->context;
}

int64_t pa_exc_value_suppressed(PyAdamasExcValue* v) {
    if (!v || v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    return v->suppress_context;
}

PyAdamasExcValue* pa_exc_accept_value(void) {
    exc_begin_scope();
    if (!current_exc) return exc_value_alloc("Exception", "");
    return pa_exc_value_from_exc(current_exc);
}

PyAdamasList* pa_exc_value_args(PyAdamasExcValue* v) {
    if (!v || v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    return v->args;
}

PyAdamasStr* pa_exc_value_str(PyAdamasExcValue* v) {
    /* __context__ and __cause__ are optional exception references. */
    if (!v) return str_new("None", 4);
    if (v->magic != PYADAMAS_EXCVAL_MAGIC)
        pa_raise_c("TypeError", "expected an exception instance");
    return str_new(v->message, (int64_t)strlen(v->message));
}

/* Release handler pools, suspended records, registry, and save chains on exit. */
void pa_exc_shutdown(void) {
    SuspendedNode* sn = suspended_head;
    while (sn) {
        SuspendedNode* nx = sn->next;
        if (sn->h && sn->h->heap_alloc) {
            sn->h->prev = handler_freelist;
            handler_freelist = sn->h;
        }
        free(sn);
        sn = nx;
    }
    suspended_head = NULL;
    sn = suspended_pool;
    while (sn) {
        SuspendedNode* nx = sn->next;
        free(sn);
        sn = nx;
    }
    suspended_pool = NULL;
    /* Generators still paused inside a try block at exit leave records here. */
    while (handler_top) {
        PyAdamasHandler* h = handler_top;
        handler_top = h->prev;
        if (h->heap_alloc) free(h);
    }
    while (handler_freelist) {
        PyAdamasHandler* h = handler_freelist;
        handler_freelist = h->prev;
        free(h);
    }
    while (exc_regs) {
        ExcReg* r = exc_regs;
        exc_regs = r->next;
        free(r->child);
        free(r->parent);
        free(r);
    }
    while (exc_node_top) {
        PyAdamasExcNode* n = exc_node_top;
        exc_node_top = n->prev;
        while (n->top) {
            PyAdamasExcSave* s = n->top;
            n->top = s->up;
            free(s);
        }
        free(n);
    }
    while (exc_save_top) {
        PyAdamasExcSave* s = exc_save_top;
        exc_save_top = s->up;
        free(s);
    }
    pa_exc_node_depth = 0;
}

MARK(pa_eh_enter);
MARK(pa_eh_leave);
MARK(pa_exc_accept);
MARK(pa_exc_accept_instance);
MARK(pa_exc_accept_value);
MARK(pa_exc_chain_injected);
MARK(pa_exc_clear);
MARK(pa_exc_ctx_load);
MARK(pa_exc_ctx_save);
MARK(pa_exc_depth);
MARK(pa_exc_detach_values);
MARK(pa_exc_done);
MARK(pa_exc_enter);
MARK(pa_exc_explicit_cause);
MARK(pa_exc_free_save_chain);
MARK(pa_exc_from_value);
MARK(pa_exc_is_registered);
MARK(pa_exc_leave);
MARK(pa_exc_mark_saved);
MARK(pa_exc_matches);
MARK(pa_exc_message);
MARK(pa_exc_prepare_reraise);
MARK(pa_exc_register);
MARK(pa_exc_reraise);
MARK(pa_exc_reraise_value_if);
MARK(pa_exc_shutdown);
MARK(pa_exc_take_value);
MARK(pa_exc_type_name);
MARK(pa_exc_unwind);
MARK(pa_exc_unwind_handled);
MARK(pa_exc_value_args);
MARK(pa_exc_value_cause);
MARK(pa_exc_value_context);
MARK(pa_exc_value_from_exc);
MARK(pa_exc_value_new);
MARK(pa_exc_value_new_args);
MARK(pa_exc_value_str);
MARK(pa_exc_value_suppressed);
MARK(pa_exc_value_type_name);
MARK(pa_frame_unwind);
MARK(pa_gen_release_handlers);
MARK(pa_handler_discard);
MARK(pa_handler_discard_record);
MARK(pa_handler_free);
MARK(pa_handler_leave);
MARK(pa_handler_push);
MARK(pa_handler_rearm);
MARK(pa_handler_suspend);
MARK(pa_raise);
MARK(pa_raise_args);
MARK(pa_raise_c);
MARK(pa_raise_instance);
MARK(pa_raise_instance_prep);
MARK(pa_raise_own);
MARK(pa_raise_prep);
MARK(pa_raise_value);
MARK(pa_raise_value_from);
MARK(pa_raise_value_from_prep);
MARK(pa_recursion_guard);
MARK(pa_reraise);
