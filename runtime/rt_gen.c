// rt_gen.c —— 生成器帧与 next/send/close
#include "rt_internal.h"

/* b1：release 侧表登记函数（定义在文件末尾，pa_gen_new 先用）。 */
static void gen_rel_register(void* resume, void (*release)(void*));

/* ── 生成器 ───────────────────────────────────────────────────── */

/* PEP 479：StopIteration 不该从生成器/协程帧里逃到调用方（for 循环会
   把它当成「正常结束」静默提前收尾）。CPython 3.7+ 在帧边界把它转成
   RuntimeError，这里做同一件事：就地改类型与消息，保留对象身份，已经
   挂上的逻辑帧 traceback 也就跟着保留（__context__ 链本项目没建模）。 */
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
    /* 下一次观察要得到 RuntimeError，不能再返回原来的 StopIteration。 */
    e->no_args = false;
    e->translated = true;
}

/* 帧负载：
   [state][status][sent][out][resume][closing][kind][waiter][exc][cur][slot..]
   resume 是状态机入口（void (*)(void*, int64_t)），由生成代码按 state
   分发；槽位属于帧，所以 yield/await 只需要返回，不需要保存栈。
   status: 0 未开始/挂起，1 已结束，2 异常逃出，3 awaiting，4 已排队。
   kind: 0 生成器，PYADAMAS_CORO_MAGIC 协程；waiter 是等待本对象的协程/
   gather/task；exc 是待注入的异常；cur 是协程当前等待的 awaitable
   （借用的观察指针，取消时靠它解绑）。 */

void pa_gen_finalize(void* g);
void pa_handler_discard_record(void* p);
void pa_gen_release_handlers(void* g);

/* 把 handler_top 退回到 stop，沿途的记录逐个归还 freelist。
 *
 * 生成器在 yield / 异常 / close 时，resume 内部可能压过若干 handler 记录
 * （try / finally / with 各一条）。这些记录是 pa_handler_push 从堆上分配
 * 的，生成器退出时必须还回去，否则每跑一次泄漏几百字节。
 *
 * 只处理 (stop, handler_top] 这一段：更外层（调用方）的记录不能动。 */
static void unwind_handlers_to(PyAdamasHandler* stop) {
    while (handler_top && handler_top != stop) {
        PyAdamasHandler* dead = handler_top;
        handler_top = dead->prev;
        pa_handler_discard_record(dead);
    }
    handler_top = stop;
}

void gen_destroy(void* g) {
    /* 被引用计数抛弃：跑跨 yield 的 finally/with 清理。清理期间抛出的
       异常（__exit__ 自己失败）在 finalize 里吞掉。 */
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
    // finalize 之后生成器状态已是终态（p[1] != 0），不会再 resume。
    // 把它名下挂起中的 handler 记录归还 freelist。
    pa_gen_release_handlers(g);
    // out 里可能还留着生成器的 return 值：没人取走就在这里释放。
    if (p[3]) {
        pa_rc_dec_unknown(p[3]);
        p[3] = 0;
    }
}

void* pa_gen_new(int64_t n_slots, int64_t resume, int64_t release, int64_t kind) {
    if (n_slots < 0) panic_c("negative generator slot count");
    int64_t size = (PYADAMAS_GEN_HEADER + n_slots) * 8;
    void* g = rc_alloc(size, gen_destroy, (void (*)(void*))(uintptr_t)release, PYADAMAS_RC_OBJ_GEN);
    int64_t* p = (int64_t*)g;
    p[0] = 0;      /* state */
    p[1] = 0;      /* status */
    p[2] = 0;      /* sent */
    p[3] = 0;      /* out */
    p[4] = resume; /* 代码地址，不是堆对象 */
    p[5] = 0;      /* closing */
    p[6] = kind == 1 ? PYADAMAS_CORO_MAGIC : (kind == 2 ? PYADAMAS_AGEN_MAGIC : 0);
    p[7] = 0;      /* waiter */
    p[8] = 0;      /* 待注入异常（PyAdamasException*，malloc） */
    p[9] = 0;      /* 当前等待的 awaitable（借用观察指针） */
    gen_rel_register((void*)(uintptr_t)resume, (void (*)(void*))(uintptr_t)release);
    return g;
}

/* 释放帧里持有引用的槽：调用生成的 gcrel（逐槽 dec + 清零），
   幂等。异常从 resume 逃出时用它，避免槽引用一直挂到对象销毁。 */
void pa_gen_release_slots(void* g) {
    if (!g) return;
    /* 0.695：release 已由 resume 侧表提供（b1），RC 头不再存指针。 */
    pa_gen_release_indirect(g);
}

/* Status 5 is reserved for an active synchronous frame. Check before
   touching sent, exception or close state, including indirect re-entry. */
static void gen_check_idle(const int64_t* p) {
    if (p && p[1] == 5) pa_raise_c("ValueError", "generator already executing");
}

int64_t gen_run(void* g, int64_t sent, int* done) {
    int64_t* p = (int64_t*)g;
    gen_check_idle(p);
    if (p[1]) {
        *done = 1;
        return 0;
    }
    void* previous_owner = pa_gen_owner;
    p[2] = sent;
    p[5] = 0;
    /* 异常可能从 resume 里一路 longjmp 出去：这里兜一层，把它标记成
       aborted（2），否则生成器对象销毁时会把已经跑过的 finally/__exit__
       再跑一遍。异常本身照常转抛给调用方。 */
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* 栈记录：不能进 freelist */
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_node_depth;
    /* 生成器体**永远**走 setjmp 路径（它有 C 级兜底，抓不到 _Unwind）。
       如果调用方正在零开销 try 的保护区里（pa_eh_depth > 0），生成器内部
       抛出的异常会被 exc_longjmp 误判成「走 _Unwind」，从而穿过这层 setjmp
       直接展开到调用方 —— 语义错乱（实测：throw 之后生成器状态不对）。
       所以进出生成器时把 pa_eh_depth 摘掉，出来再装回。 */
    int saved_eh_depth = pa_eh_depth;
    pa_eh_depth = 0;
    if (PA_SETJMP(h.env) != 0) {
        // 异常从 resume 里一路 longjmp 出来：resume 内部压过的 handler
        // 记录（try/finally/with 各一条）留在链上，但 handler_top 现在
        // 直接跳回 h.prev —— 那些记录既不在链上、也没人归还，永久泄漏。
        // ASan 实测 162_pep479 / 119_gen_except_suspend 各泄漏一条。
        // 从 h.prev 到 handler_top 之间（不含两端）的记录都是这次 resume
        // 压的，逐个归还。
        // 先固定住「gen_run 自己的 handler」：h 是本函数的栈变量，
        // 循环里不能反复读 h.prev —— handler_top 一变，那个比较就失去意义，
        // 而且 h 自己也可能被误判成要回收的记录（stack-use-after-return）。
        pa_gen_set_handler_owner(previous_owner);
        unwind_handlers_to(h.prev);
        p[1] = 2;
        p[5] = 0;
        p[2] = 0;
        p[3] = 0;
        /* 异常跳过了 resume 的出口清理：帧里的堆槽现在就要释放，
           否则只要生成器对象还被引用着，这些值就永远不回收。 */
        pa_gen_release_slots(g);
        pa_rc_cleanup(h.mark);
        /* resume 里换上的异常上下文也要退掉，恢复成调用方那一份。 */
        pa_exc_unwind(exc_depth0);
        /* PEP 479：StopIteration 逃出生成器帧 -> RuntimeError。转换放在
           trace 挂载之前，未捕获时打印的仍是这一层的逻辑帧。 */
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
    /* 快路径：resume 没改变异常上下文/临时值栈时不必跨 TU 调用清理函数。 */
    if (pa_exc_node_depth != exc_depth0) pa_exc_unwind(exc_depth0);
    if (temp_len != h.mark) pa_rc_cleanup(h.mark);
    if (p[1]) {
        pa_eh_depth = saved_eh_depth;
        *done = 1;
        return 0;
    }
    *done = 0;
    int64_t v = p[3];
    p[3] = 0;  /* 引用转移给调用方 */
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
        if (box & 2) return iter_none();
        pa_own_inc(own, fallback);
        return fallback;
    }
    return pa_dynamic_scalar(v, box);
}

/* Shared by numeric dict.get, next and anext. Input is a machine word,
   not a double argument. Keep the historic bit 4 for old callers. */
int64_t pa_dynamic_scalar(int64_t v, int64_t box) {
    if (box & 16) return pa_dyn_none();
    if ((box & 4) && !v) return pa_any_box_int(0);
    if (box & 8) return pa_dyn_bool(v != 0);
    if (box & 1) {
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
    int64_t v = gen_run(g, pa_dyn_none(), &done);
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* for 循环用：结束不抛异常，写 ok=0 让循环自然走出。 */
int64_t pa_gen_next_opt(void* g, int64_t* ok) {
    int done = 0;
    int64_t v = gen_run(g, pa_dyn_none(), &done);
    if (ok) *ok = done ? 0 : 1;
    return v;
}

int64_t pa_gen_send(void* g, int64_t sent, int64_t non_none) {
    if (!g) pa_raise_c("TypeError", "'send' expects a generator");
    /* CPython 协议：未启动（state==0 且未结束）的生成器只接受 send(None)。
       原来直接把 sent 写进 p[2] 再 resume，`g.send(5)` 会静默启动并丢掉 5。

       unknown 表示里 None 与整数 0 的机器字都是 0（legacy 口径），运行期
       分不出 send(0) 与 send(None)：non_none 由调用点按实参**静态类型**给出
       （非 None/Optional/unknown 即 1），保证 send(0) 也能在未启动时被拦下。 */
    int64_t* p = (int64_t*)g;
    gen_check_idle(p);
    if (!p[1] && p[0] == 0 && (non_none || !pa_any_is_none(sent)))
        pa_raise_c("TypeError", "can't send non-None value to a just-started generator");
    int done = 0;
    /* Synchronous frames do not have an awaitable. Preserve explicit
       send(0) across resume without changing the sent machine word. */
    if (!p[6]) p[9] = non_none;
    int64_t v = gen_run(g, sent, &done);
    if (!p[6]) p[9] = 0;
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* yield from：驱动子生成器一步，结束时写 ok=0 而不抛异常。
   unknown 静态类型在这里兜底：不是生成器帧就报 TypeError。 */
int64_t pa_gen_send_opt(void* g, int64_t sent, int64_t* ok) {
    if (!g) pa_raise_c("TypeError", "'yield from' expects an iterable");
    PyAdamasRc* h = (PyAdamasRc*)g - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_GEN ||
        h->size < (int64_t)PYADAMAS_GEN_HEADER * 8 || *(int64_t*)g == PYADAMAS_AWAIT_MAGIC)
        pa_raise_c("TypeError", "'yield from' expects a generator");
    int done = 0;
    int64_t v = gen_run(g, sent, &done);
    if (ok) *ok = done ? 0 : 1;
    if (done) {
        // 子生成器结束：out 里是它的 return 值，引用转移给外层。
        int64_t* p = (int64_t*)g;
        int64_t rv = p[3];
        p[3] = 0;
        return rv;
    }
    return v;
}

/* throw / yield from 转发共用：确认 g 是生成器帧，否则按 TypeError 报错。 */
static int64_t* gen_frame_or_raise(void* g, const char* what) {
    if (!g) pa_raise_c("TypeError", what);
    PyAdamasRc* h = (PyAdamasRc*)g - 1;
    if (!rc_index_has(h) || h->kind != PYADAMAS_RC_OBJ_GEN ||
        h->size < (int64_t)PYADAMAS_GEN_HEADER * 8 || *(int64_t*)g == PYADAMAS_AWAIT_MAGIC)
        pa_raise_c("TypeError", what);
    return (int64_t*)g;
}

/* gen.throw(exc)：把异常注入当前挂起点，由生成代码的 throw 分发重新抛出，
   生成器自己的 try/except 能接住。已经结束的生成器没有挂起点可注入，
   按 CPython 语义把异常直接抛给调用方。 */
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
    int64_t v = gen_run(g, pa_dyn_none(), &done);
    if (done) pa_raise_c("StopIteration", "");
    return v;
}

/* yield from 的 throw 转发：exc 是 owned 的 PyAdamasException*，交给子生成器
   的挂起点。子生成器结束（StopIteration）时把它的 return 值交给外层作为
   yield from 的值；其余异常从子生成器逃出后原样向外层传播。 */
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
        // 子生成器早已结束：异常在 yield from 处重新抛出。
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
    int64_t v = gen_run(g, pa_dyn_none(), &done);
    if (ok) *ok = done ? 0 : 1;
    if (done) {
        int64_t rv = p[3];
        p[3] = 0;
        return rv;
    }
    return v;
}

/* 显式 close()：跑挂起点之后的 finally / __exit__。清理期间抛出的异常
   同样要先把帧槽释放掉，再原样向外传。 */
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
    h.heap_alloc = 0;  /* 栈记录：不能进 freelist */
    handler_top = &h;
    int64_t exc_depth0 = pa_exc_node_depth;
    /* close() 重放 finally 时同样走 setjmp：调用方若在零开销保护区里，
       必须临时摘掉 pa_eh_depth，否则 finally 里抛的异常会绕过这层 setjmp。 */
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
        /* close() 重放 finally 时逃出的 StopIteration 同样按 PEP 479 转。 */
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

/* 引用计数归零时的清理：与 close 相同，但把清理期间抛出的异常吞掉
   （CPython 在 GC 里也忽略 close 的异常）。 */
void pa_gen_finalize(void* g) {
    int64_t* p = (int64_t*)g;
    if (!p || p[1] || !p[4]) return;
    void* previous_owner = pa_gen_owner;
    PyAdamasHandler h;
    h.prev = handler_top;
    h.mark = pa_rc_mark();
    h.frame = pa_frame_top;
    h.suspend_owner = NULL;
    h.heap_alloc = 0;  /* 栈记录：不能进 freelist */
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
    /* 正常跑完时槽已释放（空操作）；清理中途抛异常则在这里补一次。 */
    pa_gen_release_slots(g);
    p[1] = 1;
    p[5] = 0;
    p[2] = 0;
}


/* ── b1：GEN release 侧表（静态 4096，线性探测，满则 panic；不 malloc）──
   设计：release 指针按生成器函数（resume 地址）唯一 —— 同一代码地址永远是同一个
   .Lgengcrel。pa_gen_new 登记，释放时 pa_gen_release_indirect 从 payload p[4]（resume）
   反查；表大小 4096，远超「生成器函数数」（实测见报告）。 */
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
        if (e->resume == resume) return;  /* 同一函数：release 必相同，幂等 */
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
