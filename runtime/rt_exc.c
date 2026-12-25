// rt_exc.c —— 异常对象与 handler 栈展开
#include "rt_internal.h"

/* ── 异常 ─────────────────────────────────────────────────────── */

/* 展开机制：try/with/finally 在运行时压一条 handler 记录，raise 设置
   全局异常后 longjmp 到最内层 setjmp 点。记录本身用 malloc，不参与
   RC/GC；被跳过的普通函数帧由 pa_frame_unwind 按帧记录释放局部引用。 */
PA_MT_TLS PyAdamasHandler* handler_top;
PA_MT_TLS PyAdamasFrame* pa_frame_top;
PA_MT_TLS PyAdamasException* pending_exc;
PA_MT_TLS PyAdamasException* current_exc;
PA_MT_TLS PyAdamasExcSave* exc_save_top;
PA_MT_TLS void* current_exc_inst;  /* 富异常实例（有字段/方法），RC owned；0 = 普通异常 */
PA_MT_TLS PyAdamasList* pending_exc_args;  /* 多参异常的可选 args 表（RC owned）；0=无 */

/* 构造期根：多步构造出来的异常值，从「刚分配」到「交回调用方（临时栈/槽）」
   之间没有任何 GC 根。major GC 的根集合里不含 C 局部变量，而构造过程中还会
   继续分配（args 列表等），中途触发的主收集会把半成品
   当垃圾清扫，函数返回的就是悬空指针。临时值栈本身是 GC 根，而且它接管的
   正是对象自带的那个引用：end 时取回，所有权原样交还调用方。 */
static void exc_construct_begin(void* p) { pa_rc_temp(p); }
static void exc_construct_end(void* p) { pa_rc_temp_take(p); }

/* 展开记录也可存进 Future、挂起帧或 _Unwind 包装，不能只扫描 pending/current。
   用记录自身串起所有已物化的值，插入、摘除都是 O(1)，不另分配身份表节点。
   cause 只由原值持有，不递归复制（允许 raise e from e 和更长的环）。 */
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

/* 进程退出时整堆按任意顺序清扫；必须在第一个值被清扫前摘掉这些边。 */
void pa_exc_detach_values(void) {
    while (exc_value_roots) exc_drop_value(exc_value_roots);
}

/* 只释放 target 之上（更内层）的帧：target 所在函数还要继续执行，
   它的槽由自己正常退出时释放。先清空槽再 dec，析构里如果重入到用户
   代码也不会二次释放同一份引用。 */
void pa_frame_unwind(PyAdamasFrame* target) {
    for (PyAdamasFrame* f = pa_frame_top; f && f != target; f = f->prev) {
        for (int64_t i = 0; i < f->n; ++i) {
            /* 低位标记：bit0 = 槽里可能是非堆值（unknown 流过静态堆槽），
               必须走注册表判断；bit1 = 只给 GC 扫描的借来引用，这里不能
               释放。 */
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
    /* 内部 C 错误用空消息表示无参；用户传入的空串走 exc_new_len 或原值。 */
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
    c->handler_cfa = 0;  /* 克隆体是新抛出上下文，旧 handler CFA 不沿用 */
    return c;
}

/* 自定义异常类的父类表：按模块初始化顺序注册。名字都是 malloc 的，
   生命周期到进程结束。 */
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

/* P4（lang_gaps）：裸类名是不是注册过的自定义异常类。类对象 repr 用：
   异常类按 CPython 显示完整限定名（<class '__main__.MyErr'>），普通用户类
   保持 pa 既有的末段口径（门控关的程序行为不变）。 */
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
    /* 不在表里的名字按 Exception 的子类处理：代码生成层只放行
       内置异常名，这里主要是给别名和新增名字留一条保守路径。 */
    if (strcmp(name, "BaseException") == 0) return NULL;
    return "Exception";
}

int exc_is_a(const char* child, const char* want) {
    const char* fast = child;
    while (child) {
        if (strcmp(child, want) == 0) return 1;
        child = exc_parent(child);
        if (fast) fast = exc_parent(fast);
        if (fast) fast = exc_parent(fast);
        if (child && fast && strcmp(child, fast) == 0) return 0;
    }
    return 0;
}

void exc_print_uncaught(PyAdamasException* e) {
    pa_print_lock();   /* 0.899：与 print 语句共享输出锁，避免合并成半行 */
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

/* 表驱动展开（--zero-cost-exc）的嵌套深度。由生成代码在进入/离开零开销
   try 时通过 pa_eh_enter()/pa_eh_leave() 维护；> 0 表示当前正处于这样的
   保护区里，此时抛出必须走 _Unwind（setjmp 路径的 handler 栈抓不到它）。
   用计数器而不是布尔：嵌套 try 时内层退出不能把外层的标记清掉。 */
PA_MT_TLS int pa_eh_depth;

void pa_eh_enter(void) { ++pa_eh_depth; }
void pa_eh_leave(void) {
    /* 同帧直接跳转可绕开 exc_longjmp 和 pa_eh_throw。正常离开不需要展开。 */
    if (__builtin_expect(pending_exc != NULL, 0)) pa_exc_unwind_handled();
    if (pa_eh_depth > 0) --pa_eh_depth;
}

/* 0.951（异常审计 P0-1）：**按「抛出点属于哪一层 EH 域」决定走哪条路**。

   问题：`pa_eh_depth > 0 → 走 _Unwind` 是**进程级**判断，而 pa_eh_depth 会
   跨函数被动态继承 —— 只有 4 处 C 帧（rt_gen/rt_async/rt_agen/rt_vthread）
   显式存-清-恢复，生成代码的被调函数从不屏蔽。于是：

       调用方在零开销 try 里（pa_eh_depth > 0）
       → 被调方里走 setjmp 的 try/with 抛异常时被误判成 _Unwind
       → 穿过自己那层 setjmp：except 被跳过、__exit__ 不执行、记录留链

   最小复现（-O0..-O3 全错，--no-zero-cost-exc 才对）：callee 的 try 含 with
   （走 setjmp），caller 的 try 是零开销 → callee 返回外层 handler 的值 99。

   **修法（纯运行时，不改 codegen）**：判据不该看「当前全局深度」，而该看
   「最深那层 setjmp handler 属于哪一个 EH 域」。做法是在 handler 上记下它
   压入时的 pa_eh_depth（h->eh_depth）；抛出时比较：

       handler_top && handler_top->eh_depth == pa_eh_depth
           → 深度是本函数自己贡献的 → 走 longjmp（本层 setjmp 能接住）
       否则
           → 深度是外层贡献的，本层 setjmp 不该接 → 走 _Unwind

   这样不需要分析函数形状、不需要扫 AST、不需要在函数入口插任何指令：
   信号本来就存在 handler 记录里。 */

_Noreturn void exc_longjmp(void) {
    /* 0.951（方案 C）：**析构期间抛出 = 立刻终止**，对齐 C++ 的 std::terminate。

       必须在任何展开动作**之前**检查：一旦开始 _Unwind/longjmp，析构已经把
       帧和异常对象的状态改坏了，再想干净退出就来不及了。

       为什么不像原来那样「吞掉」：__del__ 的触发时机用户控制不了（任意一次
       RC 归零、可能在异常展开途中），抛出时状态已经不可信。吞掉会把不一致
       静默带进后续逻辑；传播会在不可预期的位置炸（实测 -O0/-O1 SIGSEGV、
       ASan 报 heap-use-after-free in pa_exc_matches）。

       C++ 遇到「析构抛异常」正是调用 std::terminate —— 这里用 abort 等价。 */
    if (pa_in_user_del) {
        fflush(stdout);
        fputs("pyadamas: fatal: exception raised inside __del__ \n"
              "  (a destructor must not raise: it runs at an unpredictable point "
              "and its failure cannot be reported reliably)\n",
              stderr);
        fflush(stderr);
        abort();
    }
    /* 表驱动区里抛出：交给 _Unwind 展开。这里不释放帧记录 —— 展开器会逐帧
       走 personality，由方案 G 在 handler 帧上一次性把被跳过的帧清掉
       （见 rt_eh.c / rt_personality.c）。 */
    /* 0.951（异常审计 P0-1）：判据从「全局深度 > 0」改成「本层 setjmp 域
       是否贡献了这些深度」。

       原判据的洞：pa_eh_depth 会跨函数动态继承。调用方在零开销 try 里时
       深度 > 0，被调方里走 setjmp 的 try/with 抛异常会被误判成 _Unwind，
       直接穿过它自己那层 setjmp —— except 被跳过、__exit__ 不执行、
       handler 记录留链（后续 panic）。

       新判据：最深那层 setjmp handler 记录着它压入时的深度（eh_depth_at_push）。
       若与当前深度相等，说明这些深度是**本函数自己**的零开销 try 贡献的
       （或者根本没有外层贡献）→ 本层 setjmp 该接住它，走 longjmp。
       若不等，说明深度是外层继承来的，本层 setjmp 不该越权接 → 走 _Unwind。

       这个信号本来就在 handler 记录里，不需要分析函数形状、不需要扫 AST、
       不需要在函数入口插指令。 */
    const int own_depth =
        (handler_top && handler_top->eh_depth_at_push == (int64_t)pa_eh_depth);
    if (pa_eh_depth > 0 && !own_depth) {
        (void)pa_eh_throw(pending_exc);
        /* 走到这里说明没人接（_URC_END_OF_STACK）或展开器内部出错。
           与下面 setjmp 路径的「没 handler」分支同样处理：打印并退出。 */
        exc_print_uncaught(pending_exc);
        // 未捕获异常：打印完就退出。先把异常对象还掉 —— 进程马上要
        // exit，不还也不影响正确性，但 LeakSanitizer 会把它报成
        // Direct leak（ASan 实测 34_exception_chain / 39_match_advanced）。
        pa_eh_done();
        pa_exc_clear();
        exit(1);
    }
    if (!handler_top) {
        exc_print_uncaught(pending_exc);
        pa_exc_clear();
        exit(1);
    }
    /* 跳过的帧不会再执行自己的出口清理：按记录把里面的堆引用释放掉。 */
    pa_exc_unwind_handled();
    pa_frame_unwind(handler_top->frame);
    /* 必须和生成代码里的 _setjmp 配对：glibc 的 setjmp 存信号掩码，
       _setjmp 不存，两者混用是未定义行为。 */
    PA_LONGJMP(handler_top->env, 1);
}

/* handler 记录的空闲链表。try 在热循环里每次进入都要一条记录，用
   malloc/free 的话每轮两次堆操作 —— 实测 300 万次 try 因此多花 400ms，
   占整个循环的 99%。记录严格是栈式的，空闲块复用即可，链表长度只取决于
   最大嵌套深度，不会无限增长。 */
static PyAdamasHandler* handler_freelist = NULL;

typedef struct SuspendedNode {
    PyAdamasHandler* h;
    struct SuspendedNode* next;
} SuspendedNode;

static SuspendedNode* suspended_head;
static SuspendedNode* suspended_pool;

/* 把记录从挂起表里摘掉。leave / discard / rearm 都要调 —— 记录一旦
 * 回到保护区（或直接被归还 freelist），挂起表里就不能再留着它，否则
 * 生成器销毁时会去读一条已经复用/释放的记录（ASan 实测 heap-use-after-free）。 */
static void unsuspend(PyAdamasHandler* h) {
    // **按指针查找，不能先看 suspend_owner。**
    //
    // 记录被 handler_release 归还后会被 pa_handler_push 复用给别的
    // handler，那时 suspend_owner 已经被重置成 NULL。如果这里以
    // `!h->suspend_owner` 提前返回，旧节点就永远留在挂起表里 ——
    // 生成器销毁时遍历到它，读 n->h->suspend_owner 就是读已释放内存
    // （ASan 实测 heap-use-after-free，123_finally_yield / 119）。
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
/* Win64 上不能用 CRT 的 setjmp/longjmp：msvcrt 的 longjmp 会走 SEH 展开，
   而我们生成的汇编函数没有 .pdata/.xdata 条目（那段代码不走 GCC），
   展开会失败。这里自带一对：只保存/恢复非易失寄存器 + rsp + 返回地址，
   完全不依赖展开信息。布局 Must 与生成代码一致（都用 handler 记录首字段）。
   布局（与 pa_win_longjmp 共用，调用点只把它当不透明 240 字节）：
     0 rsp / 8 rbx / 16 rbp / 24 rdi / 32 rsi / 40 r12 / 48 r13 / 56 r14
     / 64 r15 / 72 返回地址 / 80+16*i xmm(6+i)，i=0..9 共 160 字节。
   注意这里**不**保存 xmm6–15。Win64 的 ABI 确实把它们算作非易失，但：
   本编译器的浮点槽提升只在「函数内没有任何调用」时发生，而带 try 的函数
   一定会有调用，所以生成代码里不会有跨 setjmp 存活的 xmm 常驻值；运行时
   的 C 代码由 GCC 编译，它自己会保证非易失寄存器。实测给这里加上 xmm
   保存/恢复反而会让 27_runtime / 30_future_cb / 62_re_subfn 等用例从通过
   变成失败（probable 原因：longjmp 时恢复 xmm 与 resume 路径上仍然活着的
   浮点临时值冲突）。故保持与 POSIX 分支一致的寄存器集合。 */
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

/* 正常/异常展开用：弹出记录并把受保护区产生的临时值释放掉。 */
void pa_handler_leave(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (handler_top != h) panic_c("handler stack corrupted on leave");
    handler_top = h->prev;
    pa_rc_cleanup(h->mark);
    unsuspend(h);
    handler_release(h);
}

/* 早期退出（return/break/continue）用：只弹记录，临时值留给外层
   fn/loop 水位统一清理，避免把返回值临时值提前释放。 */
void pa_handler_discard(void* p) {
    PyAdamasHandler* h = (PyAdamasHandler*)p;
    if (handler_top != h) panic_c("handler stack corrupted on discard");
    handler_top = h->prev;
    unsuspend(h);
    handler_release(h);
}

/* 生成器在 yield 处返回：handler 记录必须从全局栈上摘下来，否则后面
   任何异常都会 longjmp 进已经返回的 resume 帧。重新 resume 时按原顺序
   压回去，并重新 setjmp（由生成代码的 Setjmp 指令完成）。 */
/* 当前正在 resume 的生成器对象（gen_run / pa_gen_close / pa_gen_finalize
   在调用 resume 前后设置）。suspend 用它给记录打上归属，销毁时按归属
   找回并归还 freelist。 */
void* pa_gen_owner;

/* 生成器销毁时调用：把它名下所有挂起中的 handler 记录归还 freelist。
 *
 * 记录在挂起期间**必须保持有效**（rearm 用的就是同一个地址，生成代码从
 * 帧槽里取），所以不能提前 free。但生成器可能再也不会 resume —— 被
 * close() 后丢弃、或 finally 里抛异常直接跳出 —— 那些记录就永久泄漏。
 * ASan 实测 93_gen_exc_rc 里 300 个生成器泄漏 67200 字节。
 *
 * 归属信息直接存在记录里（suspend_owner），所以这里要扫整个 freelist
 * 之外的所有记录 —— 用一个全局登记链维护「当前处于挂起状态的记录」。 */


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

    /* 记录已经和 handler_top 脱钩了，必须**无条件**登记到挂起表 ——
     *
     * 原来只在 gen_owner 非空时登记，但实测很多 suspend 发生在
     * gen_owner 为 NULL 的上下文（生成器被 pa_gen_next_opt 驱动时，
     * owner 已经在上一轮 gen_run 结束时清掉了）。那些记录摘链之后
     * 既不在 handler_top 上、也不在挂起表里 —— 永久丢失。
     *
     * ASan 实测 162_pep479：owner=NULL 的 suspend 有 10+ 次，泄漏 240 字节。
     *
     * owner 为 NULL 时挂在一个全局「孤儿」owner 上，由 pa_exc_shutdown
     * 兜底清理；生成器销毁时按自己的 owner 找，不会误删孤儿记录。 */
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
    unsuspend(h);  // 重新进保护区，之后由 leave/discard 归还
    h->prev = handler_top;
    h->mark = pa_rc_mark();
    h->eh_depth_at_push = pa_eh_depth;
    h->frame = pa_frame_top;
    handler_top = h;
}

/* 生成器 close：挂起期间记录不在栈上，直接 free。 */
/* 生成器 close / 销毁时释放挂起的 handler 记录。
 *
 * 原来是裸 `free(p)`，有两个问题：
 *   1. 不归还 freelist —— 每次 close 都让池子少一个、多一次 malloc；
 *   2. **不从挂起表摘除** —— 表里留着一条指向已 free 内存的节点，
 *      生成器销毁时遍历到它就 heap-use-after-free。
 *      （ASan 实测 123_finally_yield / 119_gen_except_suspend）
 *
 * 改成归还 freelist 并摘除节点。归还前确认它确实不在保护区里：
 * 仍在 handler_top 链上的记录属于还没退出的 try 块，由 leave/discard 管。 */
/* 归还一条已经从全局链上摘下来的记录（异常展开路径用）。
   与 pa_handler_free 的区别：调用方已经把它从链上摘好了，这里只负责
   摘挂起表 + 归还 freelist。 */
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
        if (q == h) return;  /* 还在保护区里 */
    unsuspend(h);
    // 栈上的记录（gen_run / pa_gen_close 的本地变量）不能进 freelist ——
    // 那会把栈地址当成可复用块，后续 handler_push 从池里取到它再写就是
    // stack-use-after-return（ASan 实测 123_finally_yield）。栈记录本来
    // 就随函数返回自然消失，不需要归还。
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

/* 保存已进入的 except/清理作用域。新异常只有越过这层的保护边界时
   才能弹出它；不能在 raise 构造阶段就丢掉外层的裸 raise 目标。 */
static PA_MT_TLS PyAdamasExcSave* exc_payload_roots;

void pa_exc_mark_saved(void) {
    /* TLS 旁路槽随当前 M 扫描；不把首次抛出线程的地址注册为全局根。 */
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

/* 仍有更内层的 setjmp 或表驱动 try 时，局部接住后必须能恢复当前层。
   一个异常跳转可以同时离开多个 except（包括在被调函数中抛出）。 */
void pa_exc_unwind_handled(void) {
    while (exc_save_top && exc_save_top->handler == handler_top &&
           exc_save_top->eh_depth == pa_eh_depth)
        pa_exc_done();
}

/* 生成器/协程挂起时要把异常上下文（当前异常 + 保存节点栈）一起带走：
   恢复执行后 except 体里的 current_exc 仍然是挂起前那一个，而调用方
   在生成器返回期间看到的是它自己的上下文。 */
typedef struct PyAdamasExcNode {
    PyAdamasException* cur;
    PyAdamasExcSave* top;
    struct PyAdamasExcNode* prev;
} PyAdamasExcNode;

static PA_MT_TLS PyAdamasExcNode* exc_node_top;
/* 非 static：gen_run 每次 resume 直接读它判断是否需要 unwound（rt_gen.c）。 */
PA_MT_TLS int64_t pa_exc_node_depth;

int64_t pa_exc_depth(void) { return pa_exc_node_depth; }

/* vthread 切换用：异常上下文节点链也是栈水位全局（节点 malloc，链全局）。
   挂起 vthread 的 except 上下文必须随切换保存/恢复（rt_vthread.c）。 */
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
    // 轨迹：从帧槽取回异常对象（空槽也记 —— 「本该有值却是空」正是断点）。
    // 空对象不记：pa_exc_trace_move 自身也是这个口径，这里先判一次省掉
    // 每次 resume 一次跨 TU 调用（09_next 里 enter/leave 各占 ~4%）。
    if (gc) pa_exc_trace_move(gc, "enter", (void*)cur);
    // 两边都空时不用压节点：绝大多数 resume 都走这条快路径。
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

/* 释放一条 PyAdamasExcSave 链。
 *
 * 用在「恢复异常上下文时当前链要被换掉」的地方：被换掉的那条如果还有
 * 节点，就没人再引用它们了（pa_exc_accept_value 压的、或 pa_exc_enter 存的）。
 * 不释放就是每层嵌套泄漏 sizeof(PyAdamasExcSave) 字节。
 * ASan 实测 32_exception_value 泄漏 16 字节。 */
void pa_exc_free_save_chain(PyAdamasExcSave* s) {
    while (s) {
        PyAdamasExcSave* nx = s->up;
        exc_free(s->prev);
        exc_free_scope(s);
        s = nx;
    }
}

void pa_exc_leave(int64_t* cur, int64_t* top, int64_t token) {
    // 轨迹：把 current_exc 写回帧槽（所有权留在槽里，不是释放）。
    if (current_exc) pa_exc_trace_move(current_exc, "leave", (void*)cur);
    *cur = (int64_t)(uintptr_t)current_exc;
    *top = (int64_t)(uintptr_t)exc_save_top;
    int64_t before = pa_exc_node_depth;
    while (pa_exc_node_depth > token && exc_node_top) {
        PyAdamasExcNode* n = exc_node_top;
        exc_node_top = n->prev;
        --pa_exc_node_depth;
        // 恢复前把「当前链」还掉：它和 n->top 是两条独立的链，直接覆盖
        // exc_save_top 会让当前那条永久丢失。
        if (exc_save_top && exc_save_top != n->top) pa_exc_free_save_chain(exc_save_top);
        exc_free(current_exc);
        current_exc = n->cur;
        exc_save_top = n->top;
        free(n);
    }
    // 进入时没有压节点：调用方本来就没有异常上下文，恢复成空。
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
    /* 富实例的析构可能重入，不能再看到旧的旁路槽。 */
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

/* 与表驱动的同帧直跳共用：NULL 才表示未传实参。 */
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

/* 接管所有权的抛出：把 type/msg 拷进异常对象之后立刻释放这两个串，
   再 longjmp。给「两个串存在临时槽里、抛出去以后没人能释放」的路径用 ——
   异步 __aexit__ 的异常分支就是：挂起前 push 的临时栈随挂起丢失，槽里的
   副本又因为 longjmp 永远走不到释放点，ASan 稳定报 224 字节（type+message）。 */
void pa_raise_own(PyAdamasStr* ts, PyAdamasStr* ms) {
    pa_raise_prep(ts, ms);
    /* 内容已经拷走，两个串的所有权在这里结束。 */
    if (ts) pa_rc_dec(ts);
    if (ms) pa_rc_dec(ms);
    exc_longjmp();
}
/* 裸 raise 可以被本层 except 里面的另一个 try 接住。这种情况下原异常
   仍由当前层持有；否则直接移交给 pending，避免重复复制 traceback。 */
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

/* 运行时错误入口：固定类型名 + C 字符串消息。 */
void pa_raise_c(const char* type, const char* msg) {
    pa_exc_clear();
    pending_exc = exc_new(type, msg);
    exc_chain_current(pending_exc);
    pa_trace_capture(pending_exc, PA_CAP_NEW);
    exc_longjmp();
}
/* ── 递归栈守卫（0.952）────────────────────────────────────────
 * 深递归原来直接 SIGSEGV（`r(1000000)` → rc=139）。函数序言里把 %rsp 与
 * pa_stack_floor 比较，越界就抛 RecursionError —— 与 CPython 对齐。
 *
 * 用栈指针而不是深度计数：开销只是一条 cmp + 一条 jae，而且大帧函数
 *（局部变量多）也能被正确拦住。栈上限从 RLIMIT_STACK 取，留 256KB 余量给
 * 守卫函数自己与异常展开用。
 *
 * Windows（win64 目标）：用 VirtualQuery 取当前栈保留区基址（AllocationBase），
 * 从 TEB（GS:0x08）取 StackBase，两者之差即主栈保留大小；留 256KB 余量作为
 * pa_stack_floor。Windows 栈保护页由 OS 自动提交，但这里在触及 PAGE_GUARD
 * 之前就抛 RecursionError，与 CPython 语义对齐。Go runtime 也采用同样的
 * VirtualQuery 取栈边界做法（并额外加 16KB 保护页/外部调用余量）。
 */
void* pa_stack_floor = 0;
// 主栈的真实范围：守卫只在「当前栈指针确实落在主栈里」时抛异常。
// vthread（绿线程）跑在 mmap 出来的独立栈上，地址与主栈无关；它们有自己的
// 越界检查（rt_vthread.c 校验 ctx.sp 是否在 swap_bottom..bottom+size 内），
// 这里放行以免把正常的 vthread 运行误判成递归过深。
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
    // 不在主栈范围内（vthread 的独立栈等）→ 不做判断。
    if (pa_main_stack_base == 0 || sp > pa_main_stack_base ||
        pa_main_stack_base - sp > pa_main_stack_size)
        return;
    pa_raise_c("RecursionError", "maximum recursion depth exceeded");
}



/* ── 异常值对象 ───────────────────────────────────────────────── */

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
    /* 下面的 pa_list_new 走 rc_alloc，可能触发主收集；先把半成品挂成根。 */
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
        // args 拥有一个引用；消息字符串本身由调用方/临时栈持有。
        pa_rc_inc(msg);
        pa_list_append(v->args, (int64_t)msg, 2);
    }
    return v;
}


/* 多参异常：args 是已字符串化的实参列表（PyAdamasStr*）。message 取
   args 的逗号join，符合 CPython 对多参异常 str() 的直观；args 原样存。 */
/* 多参异常的消息 = args 的元组 repr，如 (a, b, c)。*/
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

/* 抛多参异常：args 为字符串化实参列表。 */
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

/* 多参异常值对象：args 是字符串化实参列表，message 取 join。 */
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

/* 返回一个独立的 owned 引用；绑定槽、sys.exc_info、挂起槽都不取走
   展开记录的引用。也缓存首次观察的 C 错误，保证随后裸 raise 身份不变。 */
PyAdamasExcValue* pa_exc_value_from_exc(PyAdamasException* e) {
    if (!e) return NULL;
    PyAdamasExcValue* v = e->value;
    if (v && !e->translated) {
        pa_rc_inc(v);
    } else {
        v = exc_value_alloc(e->type, e->message);
        if (e->translated && e->value) {
            /* PEP 479：原值转作新异常的显式原因。 */
            v->cause = e->value;
            v->context = e->value;
            v->suppress_context = true;
            pa_rc_inc(v->context);
            pa_rc_inc(v->cause);
            pa_gc_insert_barrier((int64_t)(uintptr_t)v->cause);
            exc_drop_value(e);
        }
        exc_bind_value(e, v);  /* 在下面 str_new 可能触发 GC 前先挂根 */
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
        /* 展开记录和可多次抛出的同一值分别拥有物理帧链。 */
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

/* 0.683（方案 A 第二步扩到值 raise）：只做「构造异常对象 + 设全局 + 捕获
   traceback」，不抛。pa_raise_value_from（longjmp 路径）与零开销直接跳路径
   （rt_eh.c 的 pa_eh_raise_prep_value）共用同一份构造语义。 */
PyAdamasException* pa_raise_value_from_prep(PyAdamasExcValue* v, PyAdamasExcValue* cause) {
    /* ABI：0 省略（保留旧原因），1 显式 from None，其余为借用的值指针。 */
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

/* 抛富异常实例：控制流仍用扁平异常做类型匹配，实例单独存起来。
   只记录类名做 except 匹配；实例在 except as e 时取回。
   0.683：拆成 prep + 抛；prep 同时服务零开销直接跳路径（rt_eh.c）。 */
PyAdamasException* pa_raise_instance_prep(void* inst, PyAdamasStr* type) {
    pa_exc_clear();
    if (!inst) {
        /* 与 pa_raise_c 的构造逐项一致（正常 lowering 不会给 null，防御而已）。 */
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

/* except 富异常 as e：取回实例，清空全局。若无富实例返回 0。
   调用方（except as e 绑定富类时）用它替代 pa_exc_accept_value。 */
void* pa_exc_accept_instance(void) {
    exc_begin_scope();
    void* inst = exc_save_top->inst;
    if (inst) pa_rc_inc(inst);  /* 交给绑定槽；作用域还要支持裸 raise */
    return inst;
}

/* finally 体要跨挂起保留待重抛异常：先把 pending 复制成异常值（堆对象，
   由帧槽持有），再清空全局指针。挂起期间调用方的 raise/clear 不会碰到它。 */
PyAdamasExcValue* pa_exc_take_value(void) {
    PyAdamasExcValue* v = pa_exc_value_from_exc(pending_exc);
    pa_exc_clear();
    return v;
}

/* finally 体结束：槽里还有异常就重新抛出（复制一份再 longjmp），
   没有就正常返回，继续执行 try 之后的代码。 */
void pa_exc_reraise_value_if(PyAdamasExcValue* v) {
    if (!v) return;
    /* P4 块3：finally 收尾重抛是**同一次展开的延续**——不走 pa_raise_value
       （那会按 VALUE 模式再捕一条当前栈前插，重复帧）。直接搬值重抛，
       phys/phys_extra 原样延续，落地时按 handler 帧裁剪。门控关时两条路径
       逐字等价（phys/extra 恒 NULL，捕获本就是空操作）。 */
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

/* 进程退出时还掉异常子系统的全局内存。
 *
 * 三处都是**纯缓存/登记表**，不影响正确性（进程都要退出了），但会让
 * LeakSanitizer 报 Direct leak，淹没真正有价值的信号：
 *
 *   * handler_freelist —— pa_handler_push 的复用池；
 *   * suspended_head/pool —— 生成器挂起中的 handler 记录（0.219 引入）；
 *   * exc_regs —— 异常继承关系登记（pa_exc_register）；
 *   * exc_node_top —— 异常上下文嵌套节点。
 *
 * 顺序：先还挂起表里的记录（它们是从 freelist 之外单独 malloc 的），
 * 再还 freelist 本身，最后还登记表。 */
void pa_exc_shutdown(void) {
    // 挂起表里的 handler 记录：整条链还掉。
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
    // 空闲节点池。
    sn = suspended_pool;
    while (sn) {
        SuspendedNode* nx = sn->next;
        free(sn);
        sn = nx;
    }
    suspended_pool = NULL;
    // **还挂在 handler_top 链上的记录**：进程退出时生成器可能还停在某个
    // 保护区里（`list(g_inner())` 消费到一半、生成器对象没销毁），那些
    // 记录既不在挂起表、也不在 freelist，是最后一块泄漏。
    // 它们都是堆分配的（栈记录的 heap_alloc=0，但栈记录不在这条链上 ——
    // 链上的都是 pa_handler_push 压的）。
    while (handler_top) {
        PyAdamasHandler* h = handler_top;
        handler_top = h->prev;
        if (h->heap_alloc) free(h);
    }
    // handler freelist 本体。
    while (handler_freelist) {
        PyAdamasHandler* h = handler_freelist;
        handler_freelist = h->prev;
        free(h);
    }
    // 异常继承登记表（child/parent 是 malloc 的字符串）。
    while (exc_regs) {
        ExcReg* r = exc_regs;
        exc_regs = r->next;
        free(r->child);
        free(r->parent);
        free(r);
    }
    // 异常上下文嵌套节点。每个节点还**挂着一条 exc_save_top 链**
    // （pa_exc_enter 把它从全局摘下来存进 n->top）。协程挂起后如果没恢复
    // （被丢弃、或程序直接退出），那条链上的 PyAdamasExcSave 就丢了 ——
    // 既不在 exc_save_top 上、也不在别处。
    // ASan 实测 32_exception_value 泄漏 16 字节（正好 sizeof(PyAdamasExcSave)）。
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
    // 全局那条链本身也要清（正常路径下它和节点链是互斥的两条）。
    while (exc_save_top) {
        PyAdamasExcSave* s = exc_save_top;
        exc_save_top = s->up;
        free(s);
    }
    pa_exc_node_depth = 0;
}
