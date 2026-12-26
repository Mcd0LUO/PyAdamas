// rt_any.c —— unknown（动态值）的最小判别支持：float 装箱 + 动态算术/比较
//
// 设计背景（0.324，旧设计文档已移除）。要点：
//
//   * 静态类型已知的路径**完全不变**：本文件的函数只有静态类型是 unknown
//     的表达式才会调用，数值热路径不会产生任何调用。
//   * unknown 仍然是一个 i64 机器字（ABI 不变），但 **float 进入 unknown 域
//     时统一装箱**成 PYADAMAS_RC_CPYFLOAT（复用 CPython 桥已有的 8 字节
//     payload 盒）。这样 unknown 里 int / float / None / bool / 堆指针可以
//     靠「堆探针 + 对象 kind」分开：CPYFLOAT 就是 float 标签。
//   * 装箱只在真正无法静态定型的路径发生（异构容器、object 槽/形参/返回），
//     热路径不装箱。
//
// 本文件只提供最小判别所需的三类入口：
//   pa_any_from_f64 / pa_any_to_f64 / pa_any_to_i64   —— 装箱/拆箱
//   pa_any_arith / pa_any_neg                          —— 动态算术
//   pa_any_cmp                                         —— 动态比较
// 字符串 <-> unknown 的转换复用 rt_str.c 的 pa_str_any（已扩展 CPYFLOAT）。

#include "rt_internal.h"

#include <math.h>

/* rt_list.c：unknown 域按值判等（元素按各自列表的 elem_kind 解释）。
   未在 rt_internal.h 导出——只有本文件的 any_unknown_eq 复用。 */
int unknown_kind_value_eq(int64_t a, int64_t b, int depth);

/* 动态算术/比较的操作码：与 src/lower_expr_ops.cpp 里的常量逐字对应。 */
enum {
    PA_ANY_ADD = 0,
    PA_ANY_SUB = 1,
    PA_ANY_MUL = 2,
    PA_ANY_DIV = 3,
    PA_ANY_FLOORDIV = 4,
    PA_ANY_MOD = 5,
};

enum {
    PA_ANY_EQ = 0,
    PA_ANY_NE = 1,
    PA_ANY_LT = 2,
    PA_ANY_LE = 3,
    PA_ANY_GT = 4,
    PA_ANY_GE = 5,
};

typedef enum {
    ANY_INT = 0,   /* 非堆标量：按 int64 解释 */
    ANY_FLOAT = 1, /* CPYFLOAT 盒 */
    ANY_STR = 2,
    ANY_OTHER = 3, /* 其它堆对象（list/dict/类实例/...） */
    ANY_BIG = 4,
} AnyKind;

typedef struct {
    AnyKind kind;
    int64_t i;
    double f;
    PyAdamasStr* s;
} AnyVal;

static void pa_any_census(int64_t w);
static void any_decode(int64_t v, AnyVal* o);

/* 实参的静态域描述符（与 src/lower_expr_ops.cpp 的 any_desc 对应）：
     'i' int/bool   —— 原始 int64
     'f' float      —— double 位模式（xmm 经 movq 传进整型实参寄存器）
     's' str        —— 堆字符串指针
     'o' 其它堆对象 —— list/dict/类实例等
     'x' unknown    —— 运行期按堆探针 + kind 判别
   静态域已知的实参不需要探针，也不改变代码生成（仍是同一条 movq）。 */
static void any_decode_typed(int64_t v, int64_t desc, AnyVal* o) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    switch (desc) {
        case 'i':
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->kind = ANY_INT;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        case 'f':
            o->kind = ANY_FLOAT;
            o->i = 0;
            memcpy(&o->f, &v, sizeof o->f);
            o->s = NULL;
            return;
        case 's':
            o->kind = ANY_STR;
            o->i = 0;
            o->f = 0.0;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case 'b':
        case 'o':
            o->kind = desc == 'b' ? ANY_BIG : ANY_OTHER;
            o->i = v;
            o->f = 0.0;
            o->s = NULL;
            return;
        default: break;
    }
    any_decode(v, o);
}

/* 把 unknown 机器字解码成「判别后的值」。堆探针与 RC/GC 用的是同一份
   判定（pa_unknown_is_heap），所以「是不是堆」在这里只有一次探测成本。 */
static void any_decode(int64_t v, AnyVal* o) {
    if (__builtin_expect(pa_any_stats_on, 0)) pa_any_census(v);
    const uint64_t nb_tag = (uint64_t)v >> 48;
    if (pa_nanbox_int_tag && nb_tag == PA_NANBOX_INT_TAG) {
        o->kind = ANY_INT;
        o->i = pa_nanbox_untag_int(v);
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if (pa_nanbox_int_tag && nb_tag == PA_NANBOX_IMM_TAG) {
        /* None/False/True：算术/比较域按 Python 值语义 0/0/1 处理。 */
        const int64_t p = pa_nanbox_imm_payload(v);
        o->kind = ANY_INT;
        o->i = p == 0 ? 0 : p - 1;
        o->f = 0.0;
        o->s = NULL;
        return;
    }
    if ((pa_nanbox_on || pa_nanbox_int_tag) && nb_tag == PA_NANBOX_PTR_TAG) {
        v = pa_nanbox_untag_ptr(v);
        o->kind = ANY_OTHER;
        o->i = v;
        o->f = 0.0;
        o->s = NULL;
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        switch (h->kind) {
            case PYADAMAS_RC_BIGINT: o->kind = ANY_BIG; break;
            case PYADAMAS_RC_CPYFLOAT:
                o->kind = ANY_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
                break;
            case PYADAMAS_RC_STR: o->kind = ANY_STR; o->s = (PyAdamasStr*)(uintptr_t)v; break;
            case PYADAMAS_RC_ANYINT:
                o->kind = ANY_INT;
                o->i = *(int64_t*)(uintptr_t)v;
                break;
            default: o->kind = ANY_OTHER; break;
        }
        return;
    }
    o->kind = ANY_INT;
    o->i = v;
    o->f = 0.0;
    o->s = NULL;
    if (!pa_unknown_is_heap(v)) return;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_ANYINT:
            o->kind = ANY_INT;
            o->i = *(int64_t*)(uintptr_t)v;
            return;
        case PYADAMAS_RC_JSONBOOL:
            o->kind = ANY_INT;
            o->i = *(int64_t*)(uintptr_t)v;
            return;
        case PYADAMAS_RC_BIGINT:
            o->kind = ANY_BIG;
            return;
        case PYADAMAS_RC_CPYFLOAT:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PYADAMAS_RC_STR:
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        default:
            o->kind = ANY_OTHER;
            return;
    }
}

/* float -> unknown：分配一个 CPYFLOAT 盒（8 字节 payload 存 double 位模式）。
   必须 tracked 分配，unknown 探针靠 RC 索引识别堆指针。 */
static void any_fcache_roots_ensure(void);  /* 定义在下面的缓存段 */
/* 0.864：统一调用约定的 float 形参入口（unknown 域装箱路径）。
   w 是调用点按 unknown 域装箱出来的 CPYFLOAT 指针（由 TLS 标志 pa_dyn_argbox 保证）。

   P5 收尾：调用点只在实参**静态类型是 float** 时装箱；调用点的形参声明是
   float、实参静态类型是 int 时原样传整数字（int→float 的隐式转换由被调侧
   负责，与 .Ldynw 包装器用 pa_any_to_f64 同口径）。原实现无条件把 w 当指针
   读 RC 头，整数实参在这里会段错误（动态方法调用/绑定的兜底闭包路径都能
   走到）。这里先做安全分类：小整数直接转；大整数/负数机器字经堆探针判非堆
   后按 int64 转；只有确认是堆对象才读头部。 */
double pa_dyn_unbox_f64(int64_t w) {
    if (__builtin_expect(pa_any_stats_on, 0)) pa_any_census(w);
    double d = 0.0;
    if (!w) return d;
    if ((uint64_t)w < 65536) return (double)(int64_t)w;
    if (!pa_unknown_is_heap(w)) return (double)(int64_t)w;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)w - 1;
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return d;
    memcpy(&d, (void*)(uintptr_t)w, sizeof d);
    return d;
}

static int64_t any_float_box(double d) {
    // 只在「首次装箱」时登记根（热路径的缓存命中不付代价；命中之前必然
    // 先有一次装箱 → 根一定已经登记）。
    any_fcache_roots_ensure();
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_CPYFLOAT);
    memcpy(p, &d, sizeof d);
    return (int64_t)(uintptr_t)p;
}

/* 动态整数盒（8 字节 payload，无出边）。只在 raw 0 需要与 None
   区分时由 next(..., None) 使用；动态算术必须按 int64 回绕，不能借用
   BIGINT（那会提升为任意精度）。 */
int64_t pa_any_box_int(int64_t v) {
    int64_t* p = (int64_t*)rc_alloc((int64_t)sizeof(int64_t), NULL, NULL,
                                    PYADAMAS_RC_ANYINT);
    *p = v;
    return (int64_t)(uintptr_t)p;
}

/* Return the value of a dynamic integer box, without treating other
   heap objects as integers. Used by dynamic dispatch paths in other files. */
int pa_any_int_box_value(int64_t v, int64_t* out) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_ANYINT) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}

/* 动态整数盒与动态 bool 盒都可作为整数键/数值参与比较。
   JSONNULL 盒不属于整数族，避免把真正的 null 与 0 合并。 */
int pa_any_intlike_box_value(int64_t v, int64_t* out) {
    if (pa_any_int_box_value(v, out)) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    if (out) *out = *(int64_t*)(uintptr_t)v;
    return 1;
}

/* ── 常量 float 盒缓存 ─────────────────────────────────────────
   异构容器里反复写入同一个字面量（counts["x"] = 1.5、append(2.5)）时，
   每次装箱都要 malloc + 索引插入。这里用 256 槽直接映射缓存「值位模式
   -> 盒」：命中只做一次哈希 + 一次 rc_inc（叶子快路径），零分配。
   槽里每个盒由缓存自己持有一个引用（rc>=1），进程退出时统一还掉。

   语义注意：命中返回的是同一个对象，所以 unknown 域里两个相等的常量
   float 用 is 比较会为 True。CPython 对 float 字面量的 interning 同样
   是实现细节（小浮点常量常被 code object 复用），项目文档把 float 的
   is 语义标为不保证。 */
#define ANY_FLOAT_CACHE_SLOTS 256
static int64_t any_fcache[ANY_FLOAT_CACHE_SLOTS];

/* M4（0.914）统计：NaN-boxing 的收益来自删掉 CPYFLOAT 盒与 is_heap 索引探针，
   这里量化两者在真实负载里的次数（PYADAMAS_ANY_STATS=1 才计数）。 */
int pa_any_stats_on;
int64_t pa_stat_any_from_f64;
int64_t pa_stat_any_from_f64_hit;
int64_t pa_stat_any_from_f64_alloc;
int64_t pa_stat_any_to_f64;
int64_t pa_stat_unknown_is_heap;
int64_t pa_stat_any_heap_legacy;
int64_t pa_stat_any_small_int;
int64_t pa_stat_any_raw_word;
int64_t pa_stat_any_raw_double_like;
int64_t pa_stat_any_tagged;
int pa_nanbox_check_on;
int pa_nanbox_on;
/* 0.931：int tag 表示是否启用（PYADAMAS_NANBOX_INT_TAG=1）。默认只保留
   nanbox 基础设施（encode/decode 接口、print 前置解码），表示=legacy。 */
int pa_nanbox_int_tag;
/* 0.935：None/bool 立即数编码（PYADAMAS_NANBOX_IMM=1，实验，默认关）。 */
int pa_nanbox_imm;

/* 0.915（NaN-boxing 阶段 1）：编解码唯一入口。当前表示不变：
   int 原样、float 仍装箱、堆指针原样。新表示原语（0xFFF8 tag）先就位，
   阶段 2 切换生产者时只改这几个函数。 */
/* 0.935：int-tag 实验模式的 None/bool 立即数编码（静态 None 仍是 0）。 */
int64_t pa_nanbox_encode_none(int64_t unused) {
    (void)unused;
    return (pa_nanbox_int_tag && pa_nanbox_imm) ? PA_NANBOX_NONE_WORD : 0;
}
int64_t pa_nanbox_encode_bool(int64_t b) {
    if (!(pa_nanbox_int_tag && pa_nanbox_imm)) return b ? 1 : 0;
    return b ? PA_NANBOX_TRUE_WORD : PA_NANBOX_FALSE_WORD;
}
/* 0.943：unknown→int 的**宽松**解码：只把 tagged int 去 tag，其它值原样透传
   （与 legacy 的「裸机器字直通」语义一致）。用于静态推断把 unknown 当 int 的
   既有代码路径（206：app(l, "s") 的 v 参数被推断成 int，legacy 直通不报错）。 */
int64_t pa_nanbox_int_lenient(int64_t v) {
    if (pa_nanbox_int_tag && pa_nanbox_is_int(v)) return pa_nanbox_untag_int(v);
    return v;
}
static int64_t pa_dyn_none_slot;
static int64_t pa_dyn_false_slot;
static int64_t pa_dyn_true_slot;

static int64_t dyn_singleton(int64_t* slot, int64_t kind, int64_t payload) {
    if (__builtin_expect(*slot != 0, 1)) return *slot;
    int64_t* p = (int64_t*)rc_alloc_leaf(sizeof(int64_t), NULL, NULL, kind);
    if (!p) panic_c("out of memory");
    *p = payload;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)(uintptr_t)p -
                                            (uint64_t)PYADAMAS_RC_HDR);
    h->rc = PYADAMAS_RC_IMMORTAL;
    *slot = (int64_t)(uintptr_t)p;
    return *slot;
}

int64_t pa_dyn_none(void) {
    return dyn_singleton(&pa_dyn_none_slot, PYADAMAS_RC_JSONNULL, 0);
}

int64_t pa_dyn_bool(int64_t b) {
    if (b) return dyn_singleton(&pa_dyn_true_slot, PYADAMAS_RC_JSONBOOL, 1);
    return dyn_singleton(&pa_dyn_false_slot, PYADAMAS_RC_JSONBOOL, 0);
}

int64_t pa_dyn_is_bool(int64_t v, int64_t want) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == (want ? 2 : 1) ? 1 : 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_JSONBOOL) return 0;
    return (*(int64_t*)(uintptr_t)v != 0 ? 1 : 0) == (want ? 1 : 0) ? 1 : 0;
}

int64_t pa_dyn_from_optional(int64_t v) {
    return v == 0 ? pa_dyn_none() : v;
}

/* Tag-preserving variant for type-tagged builds: static -> unknown passes
   tuple/set/bytes/class tags through (their heap headers share LIST/DICT/STR
   kinds). Returns {value, tag}; a null static pointer becomes the canonical
   None singleton with HEAP tag so pa_dyn_borrow normalizes it to NONE. */
PaAnyPair pa_dyn_from_optional_t(int64_t v, int64_t tag) {
    PaAnyPair r;
    r.v = v == 0 ? pa_dyn_none() : v;
    r.tag = v == 0 ? PA_TAG_HEAP : tag;
    return r;
}

int64_t pa_dyn_to_optional(int64_t v) {
    return pa_any_is_none(v) ? 0 : v;
}

/* Optional[int]（want_bool==2）自 compiler-issues #20 起用 pa_dyn_none() 单例盒
 * 表示 None、裸 i64 表示整数；Optional[bool]/Optional[float] 仍以 False/0.0 哨兵
 * 表示空，无法在不改变槽宽或容器/模块 ABI 的情况下把带标签 None 无损迁入这些槽，
 * 因此在写入前明确失败，避免把 None 的动态盒子当成整数指针或错误零值。 */
int64_t pa_dyn_to_optional_scalar(int64_t v, int64_t want_bool) {
    if (want_bool == 2) return pa_any_is_none(v) ? pa_dyn_none() : pa_any_to_i64(v);
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   want_bool
                       ? "cannot convert None to Optional[bool]: False is the static null sentinel; keep the value as object/unknown or use a tagged container"
                       : "cannot convert None to Optional[int]: 0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0;
    }
    return want_bool ? pa_truth_unknown(v) : pa_any_to_i64(v);
}

double pa_dyn_to_optional_f64(int64_t v) {
    if (pa_any_is_none(v)) {
        pa_raise_c("TypeError",
                   "cannot convert None to Optional[float]: 0.0 is the static null sentinel; keep the value as object/unknown or use a tagged container");
        return 0.0;
    }
    return pa_any_to_f64(v);
}

int64_t pa_any_is_str(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    return a.kind == ANY_STR;
}

static int64_t pa_dyn_is_tagged_none(int64_t v) {
    PyAdamasRc* h;
    if (!pa_unknown_is_heap(v)) return 0;
    h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL;
}

/* 动态/混合容器的元素仍保留 None 盒子标签；Optional[bool]/Optional[float] 槽
 * 把 False/0.0 同时当作空值，直接透传会让 None 盒子指针被当成整数/浮点位模式。
 * 仅对带堆所有权或 unknown 所有权的容器做 fail-fast；Optional[int] 与动态域
 * 共用 pa_dyn_none() 单例，lowering 不再为其注入该守卫。check_keys 用于 set 与
 * dict 键，check_values 用于 list/tuple 与 dict 值。 */
int64_t pa_dyn_optional_container_guard(
        int64_t container, int64_t is_dict,
        int64_t check_keys, int64_t check_values) {
    if (container == 0) return 0;
    if (is_dict) {
        PyAdamasDict* d = (PyAdamasDict*)(uintptr_t)container;
        if (d->len <= 0 || d->entries == NULL) return 0;
        if ((check_values && d->val_own != 0) ||
            (check_keys && d->key_own != 0)) {
            int64_t i;
            for (i = 0; i < d->nent; ++i) {
                PyAdamasDictEntry* e = &d->entries[i];
                if (e->hash == 0) continue;
                if (check_keys && d->key_own != 0 &&
                    pa_dyn_is_tagged_none(e->key)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container key to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
                if (check_values && d->val_own != 0 &&
                    pa_dyn_is_tagged_none(e->val)) {
                    pa_raise_c("TypeError",
                        "cannot convert a tagged dynamic None in a container value to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep the tagged container or explicitly validate and convert elements");
                    return 0;
                }
            }
        }
        return 0;
    }

    PyAdamasList* l = (PyAdamasList*)(uintptr_t)container;
    if (l->len <= 0 || l->data == NULL) return 0;
    if (l->elem_kind == 0 || l->elem_kind == 4) return 0;
    if (!check_values) return 0;
    int64_t i;
    for (i = 0; i < l->len; ++i) {
        if (pa_dyn_is_tagged_none(l->data[i])) {
            pa_raise_c("TypeError",
                "cannot convert a tagged dynamic None in a container element to a numeric Optional slot: 0/false/0.0 is the static empty sentinel; keep list[object]/list[unknown] or explicitly validate and convert elements");
            return 0;
        }
    }
    return 0;
}

/* Optional[str] 的空值是机器字 0；只有 None 和字符串可进入该静态槽。
 * 数字 0 在动态域是带标签的整数，不能因裸机器字恰好为 0 而被当成 None。 */
int64_t pa_dyn_to_optional_str(int64_t v) {
    if (pa_any_is_none(v)) return 0;
    if (!pa_any_is_str(v)) {
        pa_raise_c("TypeError", "expected str or None when converting to Optional[str]");
        return 0;
    }
    return v;
}

int64_t pa_any_is_none(int64_t v) {
    if (pa_nanbox_is_imm(v)) return pa_nanbox_imm_payload(v) == 0 ? 1 : 0;
    if (pa_dyn_none_slot != 0 && v == pa_dyn_none_slot) return 1;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_JSONNULL ? 1 : 0;
}

int64_t pa_nanbox_untag_value(int64_t v) {
    if (pa_nanbox_is_int(v)) return pa_nanbox_untag_int(v);
    return v;
}

int64_t pa_any_encode_int(int64_t v) {
    if (!pa_nanbox_on || !pa_nanbox_int_tag) return v;
    if (v == 0) return 0;  /* None/0 保持 0：`x is None` 等快路径不变 */
    /* 0.933：静态类型是 int 但运行期可能是 big/指针（`10 ** 20` 经 int 静态流），
       堆值不能打 int tag，原样返回。 */
    if (pa_unknown_is_heap_slow(v)) {
        /* 只有 BIGINT 需要打 tag（unknown 域的 int 表示）；其它堆值经 int 静态流
           的 legacy 直通保持原样（206：str 指针经 int 形参直通）。 */
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        if (h->kind == PYADAMAS_RC_BIGINT) return pa_nanbox_tagged_ptr((void*)(uintptr_t)v);
        return v;
    }
    if (v >= -(1LL << 47) && v < (1LL << 47))
        return (int64_t)((PA_NANBOX_INT_TAG << 48) | ((uint64_t)v & PA_NANBOX_PAYLOAD_MASK));
    /* 阶段 3a-1 第一步：只有一个字的裸 int64（静态 int 流，如 `10 ** 20` 经 int64 回绕）
       保持裸值——静态容器里同类元素就是裸 int64，归一比较依赖这一点；真正的堆 big
       已在上面 is_heap 分支打成 tagged 指针。 */
    return v;
}
int64_t pa_any_encode_f64(double v) {
    /* 0.922：nanbox 先只对 int 打 tag（heap/float 保持 legacy 表示），
       避免 raw double 与 legacy 裸 int 的歧义；float-raw 留到阶段 3。 */
    return pa_any_from_f64(v);
}
int64_t pa_any_encode_heap(void* p) {
    /* 阶段 3a-2：unknown 域的堆指针统一打 0xFFF8 tag（消费方先 untag 再解引用）。 */
    if (pa_nanbox_int_tag) return pa_nanbox_tagged_ptr(p);
    return (int64_t)(uintptr_t)p;  /* legacy 表示 */
}
void pa_nanbox_set_mode(int on) { pa_nanbox_on = on ? 1 : 0; }
void pa_nanbox_set_int_tag(int on) { pa_nanbox_int_tag = on ? 1 : 0; }

int64_t pa_any_kind_probe(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    return (int64_t)a.kind;
}

/* 新表示（阶段 2 用）：0xFFF8 | 48 位 payload。x86-64 用户态 VA 47 位，
   低 48 位足够；启动时可选校验（见 pa_nanbox_check_on）。 */
int64_t pa_nanbox_tagged_ptr(void* p) {
    return (int64_t)((0xFFF8ULL << 48) | ((uintptr_t)p & 0xFFFFFFFFFFFFULL));
}
void* pa_nanbox_untag_ptr_raw(int64_t w) {
    return (void*)((uintptr_t)w & 0xFFFFFFFFFFFFULL);
}

static int pa_any_raw_looks_double(int64_t w) {
    /* 只看指数位：0x7F0..0x7FF（含 NaN/Inf 区间）且非堆 —— 用于审计
       「unknow 域里出现了裸 double 位模式」的漏点。 */
    const uint64_t u = (uint64_t)w;
    const uint64_t exp = (u >> 52) & 0x7FFULL;
    return exp >= 0x7F0ULL;
}

/* 分类普查：只在 PYADAMAS_ANY_STATS=1 时计数。 */
static void pa_any_census(int64_t w) {
    if ((uint64_t)w >= 0xFFF8000000000000ULL &&
        (uint64_t)w <= 0xFFFAFFFFFFFFFFFFULL) {
        ++pa_stat_any_tagged;
        return;
    }
    if (w == 0) {
        ++pa_stat_any_raw_word;
        return;
    }
    if (pa_unknown_is_heap(w)) {
        ++pa_stat_any_heap_legacy;
        return;
    }
    if (w > -0x100000000LL && w < 0x100000000LL) {
        ++pa_stat_any_small_int;
        return;
    }
    ++pa_stat_any_raw_word;
    if (pa_any_raw_looks_double(w)) {
        ++pa_stat_any_raw_double_like;
        if (pa_nanbox_check_on)
            fprintf(stderr, "[nanbox-check] raw double-like word in unknown domain: 0x%016llx\n",
                    (unsigned long long)(uint64_t)w);
    }
}
static uint64_t any_fcache_bits[ANY_FLOAT_CACHE_SLOTS];

/* 缓存持有盒子的引用（rc>=1），但「缓存」是静态数组，不在临时值栈、不在帧
   记录、也不在寄存器里 —— major GC 的根集合只认识 pa_gc_add_roots 登记过的
   槽。默认模式按 RC 清扫，rc>0 的盒子不会被动；**保守模式做全量可达性
   （不看 RC）**，只被缓存持有的盒子就被当垃圾清扫，下一次命中再做
   pa_rc_inc 就打在已释放的块上（161_gc_conservative_equiv 的 SIGSEGV，
   ASan: any_float_box 分配 → gc_collect 释放 → pa_any_from_f64 里 UAF）。
   与 rt_exc.c 的 exc_root_slots 是同一个坑，修法相同：把槽地址登记成根。
   （lazy 注册：pa_gc_init 会重置根表，第一次装箱发生在初始化之后。） */
static void* any_fcache_roots[ANY_FLOAT_CACHE_SLOTS];
static int any_fcache_roots_ready;
static void any_fcache_roots_ensure(void) {
    if (any_fcache_roots_ready) return;
    any_fcache_roots_ready = 1;
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i)
        any_fcache_roots[i] = (void*)&any_fcache[i];
    pa_gc_add_roots(any_fcache_roots, (int64_t)ANY_FLOAT_CACHE_SLOTS);
}

int64_t pa_any_from_f64(double v) {
    if (pa_any_stats_on) ++pa_stat_any_from_f64;
    uint64_t bits;
    memcpy(&bits, &v, sizeof bits);
    /* 槽号取乘法散列后的**高** 8 位，且先把高 32 位折进低 32 位。
       旧实现取低 8 位：常见浮点常量（1.0/2.5/…/nan）的尾数低位全是 0，
       bits 的低 52 位为 0，乘以奇数常数后低 8 位仍是 0，再 h ^= h>>29
       也补不上 —— 所有「整齐」的 float 全落到 0 号槽，256 槽缓存退化成
       单槽：第二个不同常量起就每次重新装箱。后果之一是**同一个 float
       值两次装箱拿到不同盒**（CPYFLOAT 指针不等），容器里 x in [x]
       的同一性快捷路径失效（NaN 尤其明显：NaN != NaN，只剩同一性可依）。
       乘法后的高位对尾数低位零的分布才是均匀的（实测 256 桶 max/expected
       ≈ 1.14）。 */
    uint64_t h = bits ^ (bits >> 32);
    h *= 0x9e3779b97f4a7c15ull;
    const size_t slot = (size_t)(h >> 56) & (ANY_FLOAT_CACHE_SLOTS - 1);
    if (any_fcache[slot]) {
        if (any_fcache_bits[slot] == bits) {
            if (pa_any_stats_on) ++pa_stat_any_from_f64_hit;
            pa_rc_inc((void*)(uintptr_t)any_fcache[slot]);
            return any_fcache[slot];
        }
        /* 槽被另一个常量占用：不驱逐（可能还有引用），走普通装箱。 */
        if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
        return any_float_box(v);
    }
    if (pa_any_stats_on) ++pa_stat_any_from_f64_alloc;
    int64_t box = any_float_box(v);
    any_fcache[slot] = box;
    any_fcache_bits[slot] = bits;
    /* 缓存自己持有一份引用；调用方再拿一份。 */
    pa_rc_inc((void*)(uintptr_t)box);
    return box;
}

void pa_any_float_cache_shutdown(void) {
    for (size_t i = 0; i < ANY_FLOAT_CACHE_SLOTS; ++i) {
        if (any_fcache[i]) {
            int64_t box = any_fcache[i];
            any_fcache[i] = 0;
            pa_rc_dec((void*)(uintptr_t)box);
        }
    }
}

/* isinstance(unknown, float)：0.324 之后 float 在 unknown 里带 CPYFLOAT
   标签，可以精确判定（int/bool/None 仍是裸机器字，无法区分）。 */
int64_t pa_any_is_float(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
}

__attribute__((constructor)) static void pa_any_stats_ctor(void) { pa_any_stats_init(); }

int64_t pa_nanbox_print_prep(int64_t v) {
    if (!pa_nanbox_on) return v;
    /* 0 是 None/False/整数 0 的合法值，必须先按整数打印掉，否则调用方
       把返回值 0 当「已处理」哨兵，导致 print(0) 什么都不输出。 */
    if (v == 0) {
        pa_print_i64(0);
        return 0;
    }
    const uint64_t t = (uint64_t)v >> 48;
    if (t == PA_NANBOX_INT_TAG) {
        pa_print_i64(pa_nanbox_untag_int(v));
        return 0;
    }
    if (t == PA_NANBOX_PTR_TAG) return pa_nanbox_untag_ptr(v);
    if (t == PA_NANBOX_IMM_TAG) {
        const int64_t p = pa_nanbox_imm_payload(v);
        if (p == 0) pa_print_str(pa_str_from_none());
        else pa_print_str(pa_str_from_bool(p == 2 ? 1 : 0));
        return 0;
    }
    return v;  /* legacy 值（含 0/None、CPYFLOAT 盒、裸指针）继续走原分派 */
}

void pa_any_stats_init(void) {
    static int done;
    if (done) return;
    done = 1;
    pa_any_stats_on = getenv("PYADAMAS_ANY_STATS") != NULL;
    pa_nanbox_check_on = getenv("PYADAMAS_NANBOX_CHECK") != NULL;
    pa_nanbox_on = getenv("PYADAMAS_NANBOX") != NULL;
    pa_nanbox_int_tag = getenv("PYADAMAS_NANBOX_INT_TAG") != NULL;
    pa_nanbox_imm = getenv("PYADAMAS_NANBOX_IMM") != NULL;
}

void pa_any_stats_dump(void) {
    static int dumped;
    if (dumped) return;
    dumped = 1;
    if (!pa_any_stats_on) return;
    fprintf(stderr,
                 "[any-stats] from_f64=%lld cache_hit=%lld alloc=%lld to_f64=%lld "
                 "unknown_is_heap=%lld\n",
                 (long long)pa_stat_any_from_f64, (long long)pa_stat_any_from_f64_hit,
                 (long long)pa_stat_any_from_f64_alloc, (long long)pa_stat_any_to_f64,
                 (long long)pa_stat_unknown_is_heap);
    fprintf(stderr,
            "[any-census] heap=%lld small_int=%lld raw_word=%lld raw_double_like=%lld "
            "tagged=%lld\n",
            (long long)pa_stat_any_heap_legacy, (long long)pa_stat_any_small_int,
            (long long)pa_stat_any_raw_word, (long long)pa_stat_any_raw_double_like,
            (long long)pa_stat_any_tagged);
}

double pa_any_to_f64(int64_t v) {
    if (pa_any_stats_on) ++pa_stat_any_to_f64;
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_FLOAT: return a.f;
        case ANY_INT: return (double)a.i;
        case ANY_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == ANY_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}

int64_t pa_any_to_i64(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}

/* 静态容器的动态下标：只接受整数语义；float/str/容器不能被静默截断成整数。 */
int64_t pa_any_index_i64(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_FLOAT:
            pa_raise_c("TypeError", "indices must be integers or slices, not float");
            return 0;
        case ANY_STR:
            pa_raise_c("TypeError", "indices must be integers or slices, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "indices must be integers or slices, not object");
            return 0;
    }
}

static PyAdamasBig* any_big_ptr(AnyVal a) {
    return (PyAdamasBig*)(uintptr_t)a.i;
}

PyAdamasBig* pa_any_to_big(int64_t v) {
    AnyVal a;
    any_decode(v, &a);
    switch (a.kind) {
        case ANY_BIG:
            pa_rc_inc(any_big_ptr(a));
            return any_big_ptr(a);
        case ANY_INT: return pa_big_from_i64(a.i);
        case ANY_FLOAT: return pa_big_from_f64(a.f);
        default: pa_raise_c("TypeError", "cannot convert object to big");
    }
    return NULL;
}

/* Fresh conversions transfer their initial reference to the temporary stack,
   which protects them both against collection and exceptional exits. */
static PyAdamasBig* any_big_operand(AnyVal a) {
    if (a.kind == ANY_BIG) return any_big_ptr(a);
    PyAdamasBig* b = a.kind == ANY_INT ? pa_big_from_i64(a.i) : pa_big_from_f64(a.f);
    pa_rc_temp(b);
    return b;
}

/* Python 的 // 向下取整、% 与除数同号；x86 的 idiv 向零取整。与 codegen
   的 gen_floordiv / gen_mod 逐条同口径（含 INT64_MIN / -1 的溢出保护）。 */
static int64_t any_int_floordiv(int64_t a, int64_t b) {
    if (b == 0) {
        pa_panic_div0();
        return 0;
    }
    if (a == INT64_MIN && b == -1) {
        pa_panic_overflow();
        return 0;
    }
    int64_t q = a / b;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) --q;
    return q;
}

static int64_t any_int_mod(int64_t a, int64_t b) {
    if (b == 0) {
        pa_panic_div0();
        return 0;
    }
    if (a == INT64_MIN && b == -1) return 0;
    int64_t r = a % b;
    if (r != 0 && ((r < 0) != (b < 0))) r += b;
    return r;
}

static double any_floor_div_d(double a, double b) { return pa_math_floor_div(a, b); }
static double any_mod_d(double a, double b) { return pa_math_float_mod(a, b); }

static bool any_num(AnyVal a) {
    return a.kind == ANY_INT || a.kind == ANY_FLOAT || a.kind == ANY_BIG;
}

/* A big operand selects the same integer promotion as the static big path. */
static PaAnyPair any_big_arith(int64_t op, AnyVal x, AnyVal y) {
    if (!any_num(x) || !any_num(y)) pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* a = any_big_operand(x);
    PyAdamasBig* b = any_big_operand(y);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PA_ANY_ADD: r = pa_big_add(a, b); break;
        case PA_ANY_SUB: r = pa_big_sub(a, b); break;
        case PA_ANY_MUL: r = pa_big_mul(a, b); break;
        case PA_ANY_FLOORDIV: r = pa_big_floordiv(a, b); break;
        case PA_ANY_MOD: r = pa_big_mod(a, b); break;
        case PA_ANY_DIV: {
            double d = pa_big_truediv(a, b);
            pa_rc_cleanup(mark);
            return (PaAnyPair){any_float_box(d), PA_TAG_FBOX};
        }
        default: pa_raise_c("TypeError", "unsupported big arithmetic operation");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

static int64_t any_big_cmp(AnyVal x, AnyVal y) {
    if (y.kind == ANY_FLOAT) return pa_big_cmp_f64(any_big_ptr(x), y.f);
    if (x.kind == ANY_FLOAT) {
        int64_t c = pa_big_cmp_f64(any_big_ptr(y), x.f);
        return c == -2 ? c : -c;
    }
    int64_t mark = pa_rc_mark();
    PyAdamasBig* a = any_big_operand(x);
    PyAdamasBig* b = any_big_operand(y);
    int64_t c = pa_big_cmp(a, b);
    pa_rc_cleanup(mark);
    return c;
}

/* 动态算术：op 见上面的 PA_ANY_*。返回值遵循 unknown 域的约定：
   int 结果直接返回机器字，float 结果返回新分配的 CPYFLOAT 盒（rc=1），
   str 结果返回新字符串（rc=1）。调用方（降级器）负责把这个初始引用交给
   临时栈（RcTempUnknown）。 */
static int64_t pa_nanbox_encode_any_result(int64_t r) {
    if (!pa_nanbox_int_tag || r == 0) return r;
    /* r 可能是：旧表示 raw int、CPYFLOAT 盒、str/big 等裸堆指针。 */
    if (pa_unknown_is_heap_slow(r)) return r;  /* 0.922：堆/float 盒保持 legacy */
    return pa_any_encode_int(r);
}

static int64_t any_reuse_float_box_untagged(int64_t v, double d);

static int64_t pa_any_arith_raw(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    AnyVal x, y;
    any_decode_typed(a, desc_a, &x);
    any_decode_typed(b, desc_b, &y);

    if (x.kind == ANY_BIG || y.kind == ANY_BIG) return any_big_arith(op, x, y).v;

    /* str 拼接 / 重复：与 CPython 一致（`str + str`、`str * int`、`int * str`）。 */
    if (x.kind == ANY_STR || y.kind == ANY_STR) {
        if (op == PA_ANY_MUL) {
            /* 0.952：unknown 域也要支持字符串重复（静态类型下早就支持，动态路径
               原来直接抛 TypeError —— 同一个表达式因实参类型不同而行为不同）。
               次数的判定要宽松：多调用点（函数无法特化）时形参统一按 unknown
               传，裸整数可能被 any_decode 归到 ANY_OTHER（非堆标量）。 */
            int l_str = x.kind == ANY_STR, r_str = y.kind == ANY_STR;
            if (l_str || r_str) {
                AnyVal* o = l_str ? &y : &x;
                int64_t n = 0;
                int ok = 1;
                if (o->kind == ANY_INT) n = o->i;
                else if (o->kind == ANY_FLOAT) n = (int64_t)o->f;
                else if (o->kind == ANY_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
                else ok = 0;
                if (!ok)
                    pa_raise_c("TypeError",
                               "can't multiply sequence by non-int of type 'object'");
                return (int64_t)(uintptr_t)pa_str_repeat(l_str ? x.s : y.s, n);
            }
        }
        if (op != PA_ANY_ADD || x.kind != ANY_STR || y.kind != ANY_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        PyAdamasStr* s = pa_str_concat(x.s, y.s);
        return (int64_t)(uintptr_t)s;
    }

    bool numeric = (x.kind == ANY_INT || x.kind == ANY_FLOAT) &&
                   (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (!numeric) pa_raise_c("TypeError", "unsupported operand type(s)");

    int use_float = (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT);
    if (op == PA_ANY_DIV) use_float = 1;

    if (!use_float) {
        switch (op) {
            case PA_ANY_ADD: return (int64_t)((uint64_t)x.i + (uint64_t)y.i); /* int64 回绕语义，与静态 int 路径一致 */
            case PA_ANY_SUB: return (int64_t)((uint64_t)x.i - (uint64_t)y.i);
            case PA_ANY_MUL: return (int64_t)((uint64_t)x.i * (uint64_t)y.i);
            case PA_ANY_FLOORDIV: return any_int_floordiv(x.i, y.i);
            case PA_ANY_MOD: return any_int_mod(x.i, y.i);
            default: break;
        }
    }

    double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
    double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
    double r;
    switch (op) {
        case PA_ANY_ADD: r = da + db; break;
        case PA_ANY_SUB: r = da - db; break;
        case PA_ANY_MUL: r = da * db; break;
        case PA_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db;
            break;
        case PA_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = any_floor_div_d(da, db);
            break;
        case PA_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = any_mod_d(da, db);
            break;
        default:
            return 0;
    }
    /* 0.947：输入盒可原地复用（累计型算术每轮省一次分配/释放）。 */
    {

        int64_t reused = any_reuse_float_box_untagged(a, r);

        if (!reused) reused = any_reuse_float_box_untagged(b, r);

        if (reused) return reused;

    }
    return any_float_box(r);
}

int64_t pa_any_arith(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    /* 0.946（int-tag）：整数 +-* 的快路径——两个操作数都是「int-like」
       （0 或 tagged int）时跳过 AnyVal 解码/类型分派，直接算再编码。
       这是 u3_unknown_arith / u5_dict_multiuse 的热点。 */
    if (pa_nanbox_int_tag && op <= 2) {
        const int a_int = (a == 0) || pa_nanbox_is_int(a);
        const int b_int = (b == 0) || pa_nanbox_is_int(b);
        if (a_int && b_int) {
            const int64_t x = a == 0 ? 0 : pa_nanbox_untag_int(a);
            const int64_t y = b == 0 ? 0 : pa_nanbox_untag_int(b);
            int64_t r;
            switch (op) {
                case 0: r = x + y; break;
                case 1: r = x - y; break;
                default: r = x * y; break;
            }
            return pa_any_encode_int(r);
        }
    }
    return pa_nanbox_encode_any_result(pa_any_arith_raw(op, a, b, desc_a, desc_b));
}

int64_t pa_any_neg(int64_t v, int64_t dv) {
    AnyVal a;
    any_decode_typed(v, dv, &a);
    if (a.kind == ANY_BIG) return (int64_t)(uintptr_t)pa_big_neg(any_big_ptr(a));
    if (a.kind == ANY_FLOAT) return any_float_box(-a.f);
    if (a.kind == ANY_INT) return (int64_t)(0u - (uint64_t)a.i); /* 回绕语义 */
    pa_raise_c("TypeError", "bad operand type for unary -");
    return 0;
}

/* 动态比较：op 见 PA_ANY_EQ..GE。数值按 double 提升比较（int/float 混比
   与 CPython 一致），str 用字节序 cmp，其它堆对象只支持 ==/!=（按同一性，
   与项目既有的容器比较口径一致）。返回 0/1。 */
/* 未知域（desc != 具体种类）的相等判定：运行时认出堆对象后按内容比。
   覆盖 str（字节）、big（数值）、list/tuple（长度 + 逐元素递归；元素按
   各自列表的 elem_kind 交给 rt_list.c 的 unknown_kind_value_eq，裸 double
   按 IEEE 值比、跨 int/float 提升）；dict/set 保持同一性（与既有容器比较口径一致）。
   注意：运行时无法区分 list 与 tuple（头 kind 都是 LIST），未知域下 [..] == (..)
   的跨类型语义会按内容判等 —— 已知保守性缺口，静态类型已知时由 lowerer 提前定。 */
static int any_unknown_eq(int64_t a, int64_t b, int depth) {
    if (a == b) return 1;
    if (depth > 32) return 0;  /* 自引用容器防御 */
    /* 动态整数盒按数值与普通整数比较（0 与 None 的旧同形边界
       只在没有盒的裸机器字上保留）。 */
    {
        int64_t av = 0, bv = 0;
        const int abox = pa_any_intlike_box_value(a, &av);
        const int bbox = pa_any_intlike_box_value(b, &bv);
        if (abox || bbox) {
            if (abox && bbox) return av == bv;
            if (abox)
                return !pa_unknown_is_heap(b) && !pa_nanbox_is_int(b) && av == b;
            return !pa_unknown_is_heap(a) && !pa_nanbox_is_int(a) && bv == a;
        }
    }
    if (!pa_unknown_is_heap(a) || !pa_unknown_is_heap(b)) return 0;
    if (pa_nanbox_is_ptr(a)) a = pa_nanbox_untag_ptr(a);
    if (pa_nanbox_is_ptr(b)) b = pa_nanbox_untag_ptr(b);
    PyAdamasRc* ha = (PyAdamasRc*)(uintptr_t)((uint64_t)a - (uint64_t)PYADAMAS_RC_HDR);
    PyAdamasRc* hb = (PyAdamasRc*)(uintptr_t)((uint64_t)b - (uint64_t)PYADAMAS_RC_HDR);
    /* 用户类实例：按 vtable 元数据第 7 字的 dunder 槽表调 __eq__。
       typed 域在编译期就拿到槽号（VCall），这里补的是 unknown 域。 */
    if (ha->kind == PYADAMAS_RC_INSTANCE && hb->kind == PYADAMAS_RC_INSTANCE) {
        void* fn = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
        if (fn) return ((int64_t (*)(int64_t, int64_t))fn)(a, b) ? 1 : 0;
        return 0;
    }
    if (ha->kind == PYADAMAS_RC_STR && hb->kind == PYADAMAS_RC_STR)
        return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (ha->kind == PYADAMAS_RC_ANYINT || hb->kind == PYADAMAS_RC_ANYINT) {
        int64_t av = a, bv = b;
        if (ha->kind == PYADAMAS_RC_ANYINT) av = *(int64_t*)(uintptr_t)a;
        if (hb->kind == PYADAMAS_RC_ANYINT) bv = *(int64_t*)(uintptr_t)b;
        if ((ha->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(a)) &&
            (hb->kind == PYADAMAS_RC_ANYINT || !pa_unknown_is_heap(b)))
            return av == bv;
        return unknown_kind_value_eq(a, b, depth);
    }
    if (ha->kind == PYADAMAS_RC_BIGINT && hb->kind == PYADAMAS_RC_BIGINT)
        return pa_big_cmp((PyAdamasBig*)a, (PyAdamasBig*)b) == 0;
    if (ha->kind == PYADAMAS_RC_LIST && hb->kind == PYADAMAS_RC_LIST) {
        /* 复用 rt_list.c 的按值判等：元素按各自列表的 elem_kind 解释
           （4 = 裸 double 按 IEEE 值比，不做指针探测；跨 int/float 先提升），
           嵌套 list 的递归与深度限制也在那边完成。 */
        return unknown_kind_value_eq(a, b, depth);
    }
    return 0;
}

int64_t pa_any_cmp(int64_t op, int64_t a, int64_t b, int64_t desc_a, int64_t desc_b) {
    AnyVal x, y;
    any_decode_typed(a, desc_a, &x);
    any_decode_typed(b, desc_b, &y);
    int eq = 0, lt = 0, gt = 0;

    bool x_num = (x.kind == ANY_INT || x.kind == ANY_FLOAT);
    bool y_num = (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (any_num(x) && any_num(y) && (x.kind == ANY_BIG || y.kind == ANY_BIG)) {
        int64_t c = any_big_cmp(x, y);
        eq = c == 0;
        lt = c == -1;
        gt = c == 1;
    } else if (x.kind == ANY_INT && y.kind == ANY_INT) {
        /* 两个 int 必须按 int64 精确比较：原来统一升 double，2^53 以上的
           低位会丢（9007199254740992 与 9007199254740993 被比成相等，
 `==` 为真、`<` 为假，审计 149 的 precision）。int/float
 混比仍走下面的 double 提升（docs/language.md §比较）。 */
        eq = x.i == y.i;
        lt = x.i < y.i;
        gt = x.i > y.i;
    } else if (x_num && y_num) {
        double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
        double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
        eq = da == db;
        lt = da < db;
        gt = da > db;
    } else if (x.kind == ANY_STR && y.kind == ANY_STR) {
        int64_t c = pa_str_cmp(x.s, y.s);
        eq = c == 0;
        lt = c < 0;
        gt = c > 0;
    } else if (op == PA_ANY_EQ || op == PA_ANY_NE) {
        eq = any_unknown_eq(a, b, 0);
    } else {
        /* 类实例的 < <= > >=：unknown 域按 dunder 槽表调 __lt__（0.434）。
           有槽的一侧优先（左侧没有时用右侧的 __lt__ 反过来比）；两侧都没有槽
           维持原来的 TypeError。__le__/__ge__ 用 lt+eq 组合（没有单独槽位）。 */
        int64_t(*fa)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        int64_t(*fb)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
        if (!fa && !fb)
            pa_raise_c("TypeError", "unsupported comparison between different types");
        if (fa && fa(a, b)) lt = 1;
        else if (fb && fb(b, a)) gt = 1;
        else if (any_unknown_eq(a, b, 0)) eq = 1;
        else gt = 1;
    }
    switch (op) {
        case PA_ANY_EQ: return eq;
        case PA_ANY_NE: return !eq;
        case PA_ANY_LT: return lt;
        case PA_ANY_LE: return lt || eq;
        case PA_ANY_GT: return gt;
        case PA_ANY_GE: return gt || eq;
        default: return 0;
    }
}

/* ══════════════════════════════════════════════════════════════════
   P3 第一阶段（0.327）：shadow tag 跟值走 + float 盒原位复用。
 设计见旧设计文档（已移除）。要点：
     * 值仍是旧 unknown i64（float 仍装箱），tag 是 RC/分派快路径的判据；
       tag==UNK(0) 一律回退上面的探针路径 —— 正确性不依赖 tag 传播完备。
     * 只有「封闭活跃域」模块（含动态算术/比较，codegen 门控）才会调这些
       入口；静态已知路径与 26 个热基准不产生任何调用。
   ══════════════════════════════════════════════════════════════════ */

/* tag 编码 PA_TAG_* 定义在 rt_internal.h（rt_str.c 的 repr 也要用）：
   P3 默认堆 ⇔ tag>=3；P2（PYADAMAS_TYPE_TAGS）堆 ⇔ 3..5 或 >=8。 */

/* P2（type_tags 构建）：unknown 形参 tag 数组的**跨调用侧信道**。
   调用方在 call 前写这里（数组指针或 0），被调序言读走并立即清零。
   用它而不是 %r11 是因为跨模块/间接调用点上 %r11 已被目标地址占用，
   而运行时回调（vthread/生成器 resume）根本不会设置 %r11 —— 侧信道
   在「每次生成代码的调用都显式写 0 或数组」下永远是干净的，回调里读到
   0 即回退 UNK。vthread 是协作式单线程，所以进程级一个变量足够。 */
PA_MT_TLS int64_t pa_ptag_in;
/* 侧信道数组长度（= 被调形参个数）。被调按自己的形参个数校验，不匹配
   就整体忽略 —— 函数值/动态分派上签名不一致时宁可回退 UNK 也不能读错
   tag（错 tag 会按堆指针 inc/dec，直接 UAF/leak）。 */
PA_MT_TLS int64_t pa_ptag_len;

/* 双字返回：SysV 下 {i64,i64} 按 INTEGER/INTEGER 分类，v 进 %rax、tag 进
   %rdx —— 生成代码按这个约定落盘（codegen_call_rt.cpp）。
   PaAnyPair 定义在 rt_internal.h（此处勿重复 typedef，匿名 struct 会冲突）。 */

/* 按 tag 解码。tag 健全性由传播规则保证（设计 §3.3）：>=3 必为活堆指针，
   可以直接解引用头/kind，不需要探针。UNK 回退 any_decode（探针）。 */
static void any_decode_tag(int64_t v, int64_t tag, AnyVal* o) {
    if (tag == PA_TAG_HEAP) {
        PaDynamic value = pa_dyn_borrow(v, tag);
        v = value.v;
        tag = value.tag;
    }
    o->i = v;
    o->f = 0.0;
    o->s = NULL;
    switch (tag) {
        case PA_TAG_INT:
            /* 0.927：unknown 域的生产者给 int 打了 0xFFF9 tag；tag 侧信道说「int」
               时值可能已经是 tagged 字，必须归一，否则后续按裸 int 做加法会得到
               0xFFF2... 这类垃圾（两个 tagged 相加的进位）。 */
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->i = v;
            o->kind = ANY_INT;
            return;
        case PA_TAG_FRAW:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, &v, sizeof o->f);
            return;
        case PA_TAG_FBOX:
            o->kind = ANY_FLOAT;
            memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            return;
        case PA_TAG_STR:
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case PA_TAG_NONE:
            /* 0.953：None 是独立值，不再并入整数 0（相等/算术/哈希均区分）。 */
            o->kind = ANY_OTHER;
            o->i = 0;
            return;
        case PA_TAG_BOOL:
            if (pa_nanbox_is_int(v)) v = pa_nanbox_untag_int(v);
            o->i = v;
            o->kind = ANY_INT;
            return;
        case PA_TAG_BYTES:
            /* bytes 与 str 共用表示；算术域按 str 处理（拼接/比较口径一致）。 */
            o->kind = ANY_STR;
            o->s = (PyAdamasStr*)(uintptr_t)v;
            return;
        case PA_TAG_TUPLE:
        case PA_TAG_SET:
        case PA_TAG_CLASS:
            o->kind = ANY_OTHER;
            return;
        case PA_TAG_BIG:
            o->kind = ANY_BIG;
            return;
        case PA_TAG_HEAP: {
            /* 位图/容器只知道「是堆」，种类读头（一次加载，免探针）。 */
            PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
            if (h->kind == PYADAMAS_RC_CPYFLOAT) {
                o->kind = ANY_FLOAT;
                memcpy(&o->f, (void*)(uintptr_t)v, sizeof o->f);
            } else if (h->kind == PYADAMAS_RC_BIGINT) {
                o->kind = ANY_BIG;
            } else if (h->kind == PYADAMAS_RC_STR) {
                o->kind = ANY_STR;
                o->s = (PyAdamasStr*)(uintptr_t)v;
            } else {
                o->kind = ANY_OTHER;
            }
            return;
        }
        default:
            any_decode(v, o);
            return;
    }
}

/* i64 -> tag：容器/字段等无 tag 来源的 unknown 字，一次探针 + kind 得到
   tag（比「每次使用都探针」少）。非堆一律 INT（unknown 域里 float 已装箱，
   裸位模式不会从这些来源出现）。堆子类（tuple/set/bytes/类对象）在头 kind
   里分不开，回落 PA_TAG_HEAP（形状由头 kind 判定，见 pa_any_type）。 */
int64_t pa_any_load_tag(int64_t v) {
    if (!pa_unknown_is_heap(v)) return PA_TAG_INT;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind == PYADAMAS_RC_CPYFLOAT) return PA_TAG_FBOX;
    if (h->kind == PYADAMAS_RC_STR) return PA_TAG_STR;
    if (h->kind == PYADAMAS_RC_BIGINT) return PA_TAG_BIG;
    return PA_TAG_HEAP;
}

/* Only the legacy boundary probes untyped words. A known tag is authoritative. */
PaDynamic pa_dyn_borrow(int64_t v, int64_t tag) {
    if (tag == PA_TAG_UNK) tag = pa_any_load_tag(v);
    if (tag == PA_TAG_HEAP && v) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)v - 1;
        if (h->kind == PYADAMAS_RC_ANYINT) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_INT};
        if (h->kind == PYADAMAS_RC_JSONBOOL) return (PaDynamic){*(int64_t*)(uintptr_t)v, PA_TAG_BOOL};
        if (h->kind == PYADAMAS_RC_JSONNULL) return (PaDynamic){0, PA_TAG_NONE};
    }
    return (PaDynamic){v, tag};
}

static int dyn_has_reference(PaDynamic value) {
    switch (value.tag) {
        case PA_TAG_FBOX: case PA_TAG_STR: case PA_TAG_HEAP: case PA_TAG_TUPLE:
        case PA_TAG_SET: case PA_TAG_BYTES: case PA_TAG_CLASS: case PA_TAG_BIG:
            return value.v != 0;
        default: return 0;
    }
}

PaDynamic pa_dyn_retain(PaDynamic value) {
    if (dyn_has_reference(value)) pa_rc_inc((void*)(uintptr_t)value.v);
    return value;
}

PaDynamic pa_dyn_move(PaDynamic* slot) {
    PaDynamic value = *slot;
    *slot = (PaDynamic){0, PA_TAG_NONE};
    return value;
}

void pa_dyn_release(PaDynamic* slot) {
    PaDynamic value = pa_dyn_move(slot);
    if (dyn_has_reference(value)) pa_rc_dec((void*)(uintptr_t)value.v);
}

/* float 盒原位复用（设计 §4）：结果应为 float、reuse_ok（codegen 已证明
   该实参就是即将被结果覆盖的槽的当前值）、实参 tag==FBOX（tag 健全性保证
   可安全解引用）、盒 rc==1（唯一持有者就是那个槽；常量缓存盒/列表共享盒
   rc>=2 一律不复用）→ 原位写新 double，返回同指针并 rc++（调用方拿独立
   一份，槽的那份不动）。引用计数证明见设计 §4。 */
/* 0.947：无 tag 通道（默认/int-tag 实验）的动态 float 结果复用输入盒：
   累计型 `acc = acc + x` 每轮新建一个盒，而旧 acc 盒的 rc 恰为 1（只有槽），
   原地改写它即可，省一次 rc_alloc + rc_dec。判定与 tag 通道的 any_reuse_float_box 同口径。 */
static int64_t any_reuse_float_box_untagged(int64_t v, double d) {
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2; /* 槽的 1 + 产生者的 1 */
    return v;
}
static int64_t any_reuse_float_box(int64_t v, int64_t tag, double d, int64_t reuse_ok) {
    if (!reuse_ok || tag != PA_TAG_FBOX) return 0;
    if (pa_rc_stats_on_fast || gc_sweeping) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT || h->rc != 1) return 0;
    memcpy((void*)(uintptr_t)v, &d, sizeof d);
    h->rc = 2; /* 槽的 1 + 产生者的 1 */
    return v;
}

static PaAnyPair any_pair_i64(int64_t v) { PaAnyPair p = {v, PA_TAG_INT}; return p; }
// Matches lower_any_big_binary. Do not use these opcodes with pa_any_arith.
enum { PA_ANY_BIT_AND, PA_ANY_BIT_OR, PA_ANY_BIT_XOR, PA_ANY_BIT_POW,
       PA_ANY_BIT_SHL, PA_ANY_BIT_SHR };

static int64_t any_word_bitop(int64_t op, int64_t a, int64_t b) {
    unsigned n = (unsigned)((uint64_t)b & 63);
    switch (op) {
        case PA_ANY_BIT_AND: return a & b;
        case PA_ANY_BIT_OR: return a | b;
        case PA_ANY_BIT_XOR: return a ^ b;
        // x86 shlq/sarq mask the count, even when its signed value is negative.
        case PA_ANY_BIT_SHL: return (int64_t)((uint64_t)a << n);
        case PA_ANY_BIT_SHR:
            return a >= 0 ? (int64_t)((uint64_t)a >> n)
                          : ~(int64_t)(~(uint64_t)a >> n);
        case PA_ANY_BIT_POW: return pa_pow_i64(a, b);
        default: panic_c("invalid dynamic bit operator"); return 0;
    }
}

static PaAnyPair any_big_binary(int64_t op, int64_t a, int64_t b, AnyVal x, AnyVal y,
                                bool u64_a, bool u64_b) {
    if (x.kind != ANY_BIG && y.kind != ANY_BIG)
        return any_pair_i64(any_word_bitop(op, a, b));
    if (!any_num(x) || !any_num(y) ||
        (op != PA_ANY_BIT_POW && (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT)))
        pa_raise_c("TypeError", "unsupported operand type(s)");
    int64_t mark = pa_rc_mark();
    PyAdamasBig* p = u64_a ? pa_big_from_u64((uint64_t)a) : any_big_operand(x);
    if (u64_a) pa_rc_temp(p);
    PyAdamasBig* q = u64_b ? pa_big_from_u64((uint64_t)b) : any_big_operand(y);
    if (u64_b) pa_rc_temp(q);
    PyAdamasBig* r = NULL;
    switch (op) {
        case PA_ANY_BIT_AND: r = pa_big_and(p, q); break;
        case PA_ANY_BIT_OR: r = pa_big_or(p, q); break;
        case PA_ANY_BIT_XOR: r = pa_big_xor(p, q); break;
        case PA_ANY_BIT_POW: r = pa_big_pow(p, q); break;
        case PA_ANY_BIT_SHL: r = pa_big_lshift(p, q); break;
        case PA_ANY_BIT_SHR: r = pa_big_rshift(p, q); break;
        default: panic_c("invalid dynamic big operator");
    }
    pa_rc_cleanup(mark);
    return (PaAnyPair){(int64_t)(uintptr_t)r, PA_TAG_BIG};
}

static PaAnyPair any_invert(int64_t v, AnyVal x) {
    if (x.kind == ANY_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_not(any_big_ptr(x)), PA_TAG_BIG};
    return any_pair_i64(~v);
}

int64_t pa_any_big_binary(int64_t op, int64_t a, int64_t b, int64_t da, int64_t db) {
    AnyVal x, y;
    any_decode_typed(a, da == 'u' ? 'i' : da, &x);
    any_decode_typed(b, db == 'u' ? 'i' : db, &y);
    return any_big_binary(op, a, b, x, y, da == 'u', db == 'u').v;
}

int64_t pa_any_invert(int64_t v, int64_t desc) {
    AnyVal x;
    any_decode_typed(v, desc, &x);
    return any_invert(v, x).v;
}

PaAnyPair pa_any_big_binary_t(int64_t op, int64_t a, int64_t tag_a, int64_t b, int64_t tag_b) {
    // -1 is an argument-only hint for statically u64 operands, not a stored tag.
    AnyVal x, y;
    any_decode_tag(a, tag_a == -1 ? PA_TAG_INT : tag_a, &x);
    any_decode_tag(b, tag_b == -1 ? PA_TAG_INT : tag_b, &y);
    return any_big_binary(op, a, b, x, y, tag_a == -1, tag_b == -1);
}

PaAnyPair pa_any_invert_t(int64_t v, int64_t tag) {
    AnyVal x;
    any_decode_tag(v, tag, &x);
    return any_invert(v, x);
}

static PaAnyPair any_pair_f64(double d) {
    PaAnyPair p = {any_float_box(d), PA_TAG_FBOX};
    return p;
}

/* 动态算术（tag 版）：op/a/tag_a/b/tag_b/reuse_ok。返回 {%rax=payload,
   %rdx=tag}。语义与 pa_any_arith 逐条一致（int 回绕、//、%、str 拼接、
   异类型报错），只是解码免探针、float 结果可原位复用。 */
PaAnyPair pa_any_arith_t(int64_t op, int64_t a, int64_t tag_a,
                         int64_t b, int64_t tag_b, int64_t reuse_ok) {
    AnyVal x, y;
    any_decode_tag(a, tag_a, &x);
    any_decode_tag(b, tag_b, &y);

    if (x.kind == ANY_BIG || y.kind == ANY_BIG) return any_big_arith(op, x, y);

    if (x.kind == ANY_STR || y.kind == ANY_STR) {
        /* 0.952：tag 版同样支持 `str * int` / `int * str` 重复（与 raw 版逐条一致）。 */
        if (op == PA_ANY_MUL) {
            int l_str = x.kind == ANY_STR, r_str = y.kind == ANY_STR;
            if (l_str || r_str) {
                AnyVal* o = l_str ? &y : &x;
                int64_t n = 0;
                int ok = 1;
                if (o->kind == ANY_INT) n = o->i;
                else if (o->kind == ANY_FLOAT) n = (int64_t)o->f;
                else if (o->kind == ANY_OTHER && !pa_unknown_is_heap(o->i)) n = o->i;
                else ok = 0;
                if (!ok)
                    pa_raise_c("TypeError",
                               "can't multiply sequence by non-int of type 'object'");
                PyAdamasStr* rp = pa_str_repeat(l_str ? x.s : y.s, n);
                PaAnyPair q = {(int64_t)(uintptr_t)rp, PA_TAG_STR};
                return q;
            }
        }
        if (op != PA_ANY_ADD || x.kind != ANY_STR || y.kind != ANY_STR)
            pa_raise_c("TypeError", "unsupported operand type(s) for str");
        PyAdamasStr* s = pa_str_concat(x.s, y.s);
        PaAnyPair p = {(int64_t)(uintptr_t)s, PA_TAG_STR};
        return p;
    }

    bool numeric = (x.kind == ANY_INT || x.kind == ANY_FLOAT) &&
                   (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (!numeric) pa_raise_c("TypeError", "unsupported operand type(s)");

    int use_float = (x.kind == ANY_FLOAT || y.kind == ANY_FLOAT);
    if (op == PA_ANY_DIV) use_float = 1;

    if (!use_float) {
        switch (op) {
            case PA_ANY_ADD: return any_pair_i64((int64_t)((uint64_t)x.i + (uint64_t)y.i));
            case PA_ANY_SUB: return any_pair_i64((int64_t)((uint64_t)x.i - (uint64_t)y.i));
            case PA_ANY_MUL: return any_pair_i64((int64_t)((uint64_t)x.i * (uint64_t)y.i));
            case PA_ANY_FLOORDIV: return any_pair_i64(any_int_floordiv(x.i, y.i));
            case PA_ANY_MOD: return any_pair_i64(any_int_mod(x.i, y.i));
            default: break;
        }
    }

    double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
    double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
    double r = 0.0;
    switch (op) {
        case PA_ANY_ADD: r = da + db; break;
        case PA_ANY_SUB: r = da - db; break;
        case PA_ANY_MUL: r = da * db; break;
        case PA_ANY_DIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float division by zero");
            r = da / db; break;
        case PA_ANY_FLOORDIV:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float floor division by zero");
            r = any_floor_div_d(da, db); break;
        case PA_ANY_MOD:
            if (db == 0.0) pa_raise_c("ZeroDivisionError", "float modulo");
            r = any_mod_d(da, db); break;
        default: break;
    }
    /* 原位复用：先试左实参（acc + x 的 acc），再试右实参（x + acc）。 */
    int64_t reused = any_reuse_float_box(a, tag_a, r, reuse_ok);
    if (!reused) reused = any_reuse_float_box(b, tag_b, r, reuse_ok);
    if (reused) { PaAnyPair p = {reused, PA_TAG_FBOX}; return p; }
    return any_pair_f64(r);
}

PaAnyPair pa_any_neg_t(int64_t v, int64_t tag, int64_t reuse_ok) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    if (a.kind == ANY_FLOAT) {
        int64_t reused = any_reuse_float_box(v, tag, -a.f, reuse_ok);
        if (reused) { PaAnyPair p = {reused, PA_TAG_FBOX}; return p; }
        return any_pair_f64(-a.f);
    }
    if (a.kind == ANY_BIG)
        return (PaAnyPair){(int64_t)(uintptr_t)pa_big_neg(any_big_ptr(a)), PA_TAG_BIG};
    if (a.kind == ANY_INT) return any_pair_i64((int64_t)(0u - (uint64_t)a.i));
    pa_raise_c("TypeError", "bad operand type for unary -");
    return any_pair_i64(0);
}

/* 动态比较（tag 版）：语义与 pa_any_cmp 逐条一致。 */
int64_t pa_any_cmp_t(int64_t op, int64_t a, int64_t tag_a,
                     int64_t b, int64_t tag_b) {
    AnyVal x, y;
    any_decode_tag(a, tag_a, &x);
    any_decode_tag(b, tag_b, &y);
    int eq = 0, lt = 0, gt = 0;
    bool x_num = (x.kind == ANY_INT || x.kind == ANY_FLOAT);
    bool y_num = (y.kind == ANY_INT || y.kind == ANY_FLOAT);
    if (any_num(x) && any_num(y) && (x.kind == ANY_BIG || y.kind == ANY_BIG)) {
        int64_t c = any_big_cmp(x, y);
        eq = c == 0;
        lt = c == -1;
        gt = c == 1;
    } else if (x.kind == ANY_INT && y.kind == ANY_INT) {
        /* 与 pa_any_cmp 同口径：两个 int 精确比较，不经过 double，
           int/float 混比保持 double 提升语义。 */
        eq = x.i == y.i;
        lt = x.i < y.i;
        gt = x.i > y.i;
    } else if (x_num && y_num) {
        double da = x.kind == ANY_FLOAT ? x.f : (double)x.i;
        double db = y.kind == ANY_FLOAT ? y.f : (double)y.i;
        eq = da == db;
        lt = da < db;
        gt = da > db;
    } else if (x.kind == ANY_STR && y.kind == ANY_STR) {
        int64_t c = pa_str_cmp(x.s, y.s);
        eq = c == 0;
        lt = c < 0;
        gt = c > 0;
    } else if (op == PA_ANY_EQ || op == PA_ANY_NE) {
        eq = any_unknown_eq(a, b, 0);
    } else {
        /* tag 版与 pa_any_cmp 同口径：类实例按 dunder 槽表调 __lt__（0.434）。 */
        int64_t(*fa)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)a, 1);
        int64_t(*fb)(int64_t, int64_t) =
            (int64_t(*)(int64_t, int64_t))pa_instance_dunder_fn((void*)(uintptr_t)b, 1);
        if (!fa && !fb)
            pa_raise_c("TypeError", "unsupported comparison between different types");
        if (fa && fa(a, b)) lt = 1;
        else if (fb && fb(b, a)) gt = 1;
        else if (any_unknown_eq(a, b, 0)) eq = 1;
        else gt = 1;
    }
    switch (op) {
        case PA_ANY_EQ: return eq;
        case PA_ANY_NE: return !eq;
        case PA_ANY_LT: return lt;
        case PA_ANY_LE: return lt || eq;
        case PA_ANY_GT: return gt;
        case PA_ANY_GE: return gt || eq;
        default: return 0;
    }
}

int64_t pa_any_is_float_t(int64_t v, int64_t tag) {
    if (tag == PA_TAG_FBOX || tag == PA_TAG_FRAW) return 1;
    if (tag == PA_TAG_HEAP) {
        PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
        return h->kind == PYADAMAS_RC_CPYFLOAT ? 1 : 0;
    }
    if (tag == PA_TAG_UNK) return pa_any_is_float(v);
    return 0;
}

double pa_any_to_f64_t(int64_t v, int64_t tag) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case ANY_FLOAT: return a.f;
        case ANY_INT: return (double)a.i;
        case ANY_BIG: return pa_big_to_f64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "must be real number, not str");
            return 0.0;
        default: {
            double dv = 0.0;
            if (a.kind == ANY_OTHER && pa_dyn_call_float(a.i, &dv)) return dv;
            pa_raise_c("TypeError", "must be real number, not object");
            return 0.0;
        }
    }
}

int64_t pa_any_to_i64_t(int64_t v, int64_t tag) {
    AnyVal a;
    any_decode_tag(v, tag, &a);
    switch (a.kind) {
        case ANY_FLOAT:
            if (!isfinite(a.f) || a.f >= 9223372036854775808.0 ||
                a.f < -9223372036854775808.0)
                pa_int_from_f64_check(a.f);
            return (int64_t)a.f;
        case ANY_INT: return a.i;
        case ANY_BIG: return pa_big_to_i64((PyAdamasBig*)(uintptr_t)a.i);
        case ANY_STR:
            pa_raise_c("TypeError", "int() argument must be a number, not str");
            return 0;
        default:
            pa_raise_c("TypeError", "int() argument must be a number, not object");
            return 0;
    }
}


/* ══════════════════════════════════════════════════════════════════
   P2（0.340）：运行期类型码与 isinstance 谓词
 设计见旧设计文档（已移除）。类型码与 cpp-final:src/common/tag_defs.h 的
   PaTypeCode 逐字对应。
     * 有精确 tag（NONE/BOOL/FBOX/STR/BYTES/TUPLE/SET/CLASS）就直接用；
     * tag==HEAP 读对象头 kind（list/dict/str/CPYFLOAT/INSTANCE/OBJ）；
     * tag==UNK 先探针，再走头 kind。
   边界（文档化，不是 bug）：容器元素/字段等无 tag 来源的堆值只能按头
   kind 判型 —— tuple 与 list 同为 LIST、set 与 dict 同为 DICT、bytes 与
   全 ASCII str 同为 STR，此时报 LIST/DICT/STR（与探针口径一致，不假装
   知道）。非堆值无 tag 来源时一律 INT（None/bool/int 同形）。
   ══════════════════════════════════════════════════════════════════ */
enum {
    PA_TYPE_NONE   = 0,
    PA_TYPE_BOOL   = 1,
    PA_TYPE_INT    = 2,
    PA_TYPE_FLOAT  = 3,
    PA_TYPE_STR    = 4,
    PA_TYPE_BYTES  = 5,
    PA_TYPE_LIST   = 6,
    PA_TYPE_DICT   = 7,
    PA_TYPE_TUPLE  = 8,
    PA_TYPE_SET    = 9,
    PA_TYPE_OBJECT = 10,
    PA_TYPE_CLASS  = 11,
    PA_TYPE_OTHER  = 12,
    PA_TYPE_BIG    = 13,
};

/* 堆指针 -> 类型码（一次头加载，不探针：调用方已确认它是活堆指针）。 */
static int64_t any_type_from_heap(int64_t v) {
    if (pa_nanbox_is_ptr(v)) v = pa_nanbox_untag_ptr(v);
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    switch (h->kind) {
        case PYADAMAS_RC_STR: return PA_TYPE_STR;
        case PYADAMAS_RC_LIST: return PA_TYPE_LIST;
        case PYADAMAS_RC_DICT: return PA_TYPE_DICT;
        case PYADAMAS_RC_CPYFLOAT: return PA_TYPE_FLOAT;
        case PYADAMAS_RC_BIGINT: return PA_TYPE_BIG;
        case PYADAMAS_RC_OBJ_DATETIME: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEDELTA: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PATH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_DEQUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_FILE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_AWAIT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TIMEOUT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_COMPLEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EXCVALUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TB: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_RANDOM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_MATCH: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_REGEX: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_PROC: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_POPEN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_EVENT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_LOCK: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_QUEUE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TASKGROUP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_TEMPLATE: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_INTERP: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_VT: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CHAN: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_SEM: return PA_TYPE_OBJECT;
        case PYADAMAS_RC_INSTANCE: return PA_TYPE_OBJECT;
        /* 动态 JSON 的 null/bool 盒：isinstance(v, type(None)) / isinstance(v, bool)
           能精确判出来（P2 类型码口径）。 */
        case PYADAMAS_RC_JSONNULL: return PA_TYPE_NONE;
        case PYADAMAS_RC_JSONBOOL: return PA_TYPE_BOOL;
        case PYADAMAS_RC_ANYINT: return PA_TYPE_INT;
        case PYADAMAS_RC_OBJ_GEN:
            return PA_TYPE_OBJECT;
        case PYADAMAS_RC_OBJ_CLASS: {
            /* 类对象藏在 OBJ 里（头有 magic/cid/ctor/vtable）；异常值等
               其它 OBJ 负载不是类对象，按 OBJECT（异常类的 isinstance
               由 pa_is_exc 的静态名字路径处理）。 */
            if (h->size >= (int64_t)sizeof(PyAdamasClass)) {
                PyAdamasClass* c = (PyAdamasClass*)(uintptr_t)v;
                if (c->magic == PYADAMAS_CLASS_MAGIC) return PA_TYPE_CLASS;
            }
            return PA_TYPE_OBJECT;
        }
        default: return PA_TYPE_OBJECT;
    }
}

int64_t pa_any_type(int64_t v, int64_t tag) {
    switch (tag) {
        case PA_TAG_NONE: return PA_TYPE_NONE;
        case PA_TAG_BOOL: return PA_TYPE_BOOL;
        case PA_TAG_INT: return PA_TYPE_INT;
        case PA_TAG_FRAW: case PA_TAG_FBOX: return PA_TYPE_FLOAT;
        case PA_TAG_STR: return PA_TYPE_STR;
        case PA_TAG_BYTES: return PA_TYPE_BYTES;
        case PA_TAG_TUPLE: return PA_TYPE_TUPLE;
        case PA_TAG_SET: return PA_TYPE_SET;
        case PA_TAG_CLASS: return PA_TYPE_CLASS;
        case PA_TAG_BIG: return PA_TYPE_BIG;
        case PA_TAG_HEAP: return any_type_from_heap(v);
        default: /* PA_TAG_UNK：探针 + 头 kind（旧口径） */
            if (pa_nanbox_is_imm(v))
                return pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
            if (!pa_unknown_is_heap(v)) return PA_TYPE_INT;
            return any_type_from_heap(v);
    }
}

PyAdamasStr* pa_any_type_name(int64_t v) {
    if (v >= 65536 && pa_unknown_is_heap(v) && pa_is_slice((void*)(uintptr_t)v))
        return str_new("slice", 5);
    int64_t t = pa_any_type(v, PA_TAG_UNK);
    if (t == PA_TYPE_CLASS) return pa_class_name_any(v);
    if (t == PA_TYPE_OBJECT) {
        PyAdamasStr* nm = pa_instance_type_name(v);
        if (nm) return nm;
        return str_new("object", 6);
    }
    const char* n = "object";
    switch (t) {
        case PA_TYPE_NONE: n = "NoneType"; break;
        case PA_TYPE_BOOL: n = "bool"; break;
        case PA_TYPE_INT: n = "int"; break;
        case PA_TYPE_FLOAT: n = "float"; break;
        case PA_TYPE_STR: n = "str"; break;
        case PA_TYPE_BYTES: n = "bytes"; break;
        case PA_TYPE_LIST: n = "list"; break;
        case PA_TYPE_DICT: n = "dict"; break;
        case PA_TYPE_TUPLE: n = "tuple"; break;
        case PA_TYPE_SET: n = "set"; break;
        case PA_TYPE_BIG: n = "int"; break;
        default: n = "object"; break;
    }
    return str_new(n, (int64_t)strlen(n));
}

/* isinstance(unknown, 内置类型)：code 是 PA_TYPE_*。CPython 口径：
   object 匹配一切；int 接受 bool（bool 是 int 的子类）。 */
int64_t pa_any_type_is(int64_t v, int64_t tag, int64_t code) {
    if (code == PA_TYPE_OBJECT) return 1;
    int64_t t;
    if (tag == PA_TAG_UNK) {
        /* 0.929/0.935: tags 关闭时从值本身推断（立即数→None/Bool）。 */
        if (pa_nanbox_is_imm(v))
            t = pa_nanbox_imm_payload(v) == 0 ? PA_TYPE_NONE : PA_TYPE_BOOL;
        else if (pa_nanbox_is_int(v)) t = PA_TYPE_INT;
        else if (!pa_unknown_is_heap(v)) t = PA_TYPE_INT;
        else t = any_type_from_heap(v);
    } else {
        t = pa_any_type(v, tag);
    }
    if (code == PA_TYPE_INT) return t == PA_TYPE_INT || t == PA_TYPE_BOOL || t == PA_TYPE_BIG;
    return t == code ? 1 : 0;
}
