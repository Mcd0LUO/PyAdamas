// rt_dict.c —— 字典与集合
//
// 布局：entries 是条目数组；存活的条目用 prev/next 串成插入顺序的双向
// 链表，删除只摘链、条目留原地当墓碑，由 free_head 空闲链复用——摊还
// O(1)，不用 memmove。index 是开放寻址的索引表，槽里是「entry 下标 + 1」，
// 0 为空槽，-1 为墓碑（探测越过继续）。查找先走 4 字节的索引表（probe 链
// 常驻缓存），命中才去读 entry。按序号遍历走 order 快照，需要时从链表懒
// 重建，顺序永远是插入顺序。
#include "rt_internal.h"

/* ── 字典 / 集合 ─────────────────────────────────────────────── */

uint64_t mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ull;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebull;
    x ^= x >> 31;
    return x;
}

enum { DICT_KEY_RAW_OR_BIG = 9 };

static PyAdamasBig* dict_big_key(int64_t v) {
    // Only read a header after a successful probe. Kind 9 is emitted only
    // with the live index kept on, including for immortal BigInt literals.
    if (!pa_unknown_is_heap(v)) return NULL;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_BIGINT ? (PyAdamasBig*)(uintptr_t)v : NULL;
}

/* big 是否放得进 int64：放得进就返回数值（raw 键与同值 big 必须同哈希）。 */
static int dict_big_fits_i64(const PyAdamasBig* b, int64_t* out) {
    int64_t n = b->nd < 0 ? -b->nd : b->nd;
    if (n == 0) { *out = 0; return 1; }
    if (n > 2) return 0;
    uint64_t v = 0;
    for (int64_t i = n - 1; i >= 0; --i) v = (v << 32) | (uint64_t)(uint32_t)b->d[i];
    if (b->nd < 0) {
        if (v > 0x8000000000000000ull) return 0;
        *out = (int64_t)(0ull - v);
        return 1;
    }
    if (v > 0x7fffffffffffffffull) return 0;
    *out = (int64_t)v;
    return 1;
}

static uint64_t dict_big_hash(const PyAdamasBig* b) {
    // Normalized BigInts have a unique signed limb count and limb sequence.
    uint64_t h = 1469598103934665603ull ^ (uint64_t)b->nd;
    int64_t n = b->nd < 0 ? -b->nd : b->nd;
    for (int64_t i = 0; i < n; ++i) h = (h ^ b->d[i]) * 1099511628211ull;
    return mix64(h);
}


// 字符串键哈希（含 chash 缓存）。kind==1（静态 str 键）与「运行时才认出
// 是堆字符串的 unknown 键」共用这一份。

static int dict_key_is_instance(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_INSTANCE;
}

/* 动态浮点盒必须与整数共享数值哈希；NaN 仍按位模式、不与自身相等。 */
static int dict_key_float_box(int64_t v, double* out) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - (uint64_t)PYADAMAS_RC_HDR);
    if (h->kind != PYADAMAS_RC_CPYFLOAT) return 0;
    memcpy(out, (void*)(uintptr_t)v, sizeof *out);
    return 1;
}

static int64_t dict_float_hash(double d) {
    if (d == 0.0) return 1;
    if (isfinite(d) && d >= -9223372036854775808.0 && d < 9223372036854775808.0) {
        int64_t iv = (int64_t)d;
        if ((double)iv == d) {
            int64_t h = (int64_t)mix64((uint64_t)iv);
            return h ? h : 1;
        }
    }
    uint64_t bits = 0;
    memcpy(&bits, &d, sizeof bits);
    int64_t h = (int64_t)mix64(bits);
    return h ? h : 1;
}

static int dict_key_int_value(int64_t v, int64_t* out) {
    if (pa_any_intlike_box_value(v, out)) return 1;
    if (!pa_unknown_is_heap(v)) { *out = v; return 1; }
    return 0;
}

/* unknown 域实例相等：先 stored key 的 __eq__，再 probe 的（CPython 口径）。 */
static int dict_instance_eq(int64_t a, int64_t b) {
    void* fa = pa_instance_dunder_fn((void*)(uintptr_t)a, 0);
    if (fa) return ((int64_t (*)(int64_t, int64_t))fa)(a, b) != 0;
    void* fb = pa_instance_dunder_fn((void*)(uintptr_t)b, 0);
    if (fb) return ((int64_t (*)(int64_t, int64_t))fb)(b, a) != 0;
    return 0;
}

/* short literals have zero at +16 and live in read-only storage.
   Recompute on that legacy miss; never write through an immortal pointer. */
static inline int64_t str_hash_miss(PyAdamasStr* s) {
    int64_t hv = pa_str_hash_bytes(s->data, s->len);
    if (((const PyAdamasRc*)s - 1)->rc != PYADAMAS_RC_IMMORTAL) s->chash = hv;
    return hv;
}

static int64_t dict_str_hash(PyAdamasStr* s) {
    return s->chash ? s->chash : str_hash_miss(s);
}

// unknown 键（key_kind 3「未知/其它」，以及 9 的 raw 分支）在运行时认出
// 是堆字符串时必须按**内容**哈希/比较。`{}` 字面量在没有类型上下文时建出
// key_kind=3 的 dict（按机器字比指针）；之后用动态构造/列表元素/函数参数
// 传来的 str 当键，等值的新对象会查不到（KeyError）。判据只看运行时值。
static int dict_key_is_heap_str(int64_t v) {
    if (!pa_unknown_is_heap(v)) return 0;
    PyAdamasRc* h = (PyAdamasRc*)(uintptr_t)((uint64_t)v - PYADAMAS_RC_HDR);
    return h->kind == PYADAMAS_RC_STR;
}

/* unknown 键域（kind=3）的实例分派：有 __hash__ 槽 → 调它；只有 __eq__
   没有 __hash__ 的类按 CPython 抛 TypeError（不可哈希）；两者都没有退回机器字
   （身份语义，与 typed 域「只定义 __eq__ 的类在 dict 里按身份处理」的既有口径
   不同：unknown 域跟随 CPython 的 unhashable 判定）。 */
static int64_t dict_instance_hash(int64_t v) {
    void* fn = pa_instance_dunder_fn((void*)(uintptr_t)v, 2);
    if (fn) return ((int64_t (*)(int64_t))fn)(v);
    if (pa_instance_dunder_fn((void*)(uintptr_t)v, 0))
        pa_raise_c("TypeError", "unhashable type: 'object'");
    return 0;
}

int64_t dict_hash_value(int64_t kind, int64_t v) {
    uint64_t h;
    if (kind == 1) {
        return dict_str_hash((PyAdamasStr*)v);
    } else if (kind == 2) {
        double d;
        memcpy(&d, &v, sizeof d);
        h = (uint64_t)dict_float_hash(d);
    } else if (kind == DICT_KEY_RAW_OR_BIG) {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) v = iv;
        PyAdamasBig* b = dict_big_key(v);
        int64_t bv = 0;
        /* 放得进 int64 的 big 用**和 raw 键相同的哈希**，否则 `d[5]` 找不到
           `d[big(5)]` 写的那个槽（值相等、哈希不同）。 */
        if (!b)
            h = dict_key_is_heap_str(v) ? (uint64_t)dict_str_hash((PyAdamasStr*)v)
                                       : mix64((uint64_t)v);
        else if (dict_big_fits_i64(b, &bv)) h = mix64((uint64_t)bv);
        else h = dict_big_hash(b);
    } else if (kind == 3) {
        /* 未知键域：运行时认出堆字符串 → 按内容哈希（0.422）；用户类实例 →
           按 __hash__ 槽哈希（0.435）；其它仍按机器字。 */
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) h = mix64((uint64_t)iv);
        else {
            double df = 0.0;
            if (dict_key_float_box(v, &df)) h = (uint64_t)dict_float_hash(df);
            else if (dict_key_is_heap_str(v)) return dict_str_hash((PyAdamasStr*)v);
            else if (dict_key_is_instance(v)) {
                int64_t hv = dict_instance_hash(v);
                return hv ? hv : 1;
            }
            else h = mix64((uint64_t)v);
        }
    } else if (kind == -1) {
        /* hash() 内置的 unknown 值：按运行期种类分派，保证同值同哈希。 */
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) {
            int64_t hb = (int64_t)mix64((uint64_t)iv);
            return hb ? hb : 1;
        }
        {
            double df = 0.0;
            if (dict_key_float_box(v, &df)) return dict_float_hash(df);
        }
        if (dict_key_is_heap_str(v)) return dict_str_hash((PyAdamasStr*)v);
        if (dict_key_is_instance(v)) {
            int64_t hv = dict_instance_hash(v);
            return hv ? hv : 1;
        }
        PyAdamasBig* b = dict_big_key(v);
        if (b) {
            int64_t bv = 0;
            if (dict_big_fits_i64(b, &bv)) {
                int64_t hb = (int64_t)mix64((uint64_t)bv);
                return hb ? hb : 1;
            }
            return dict_big_hash(b);
        }
        h = mix64((uint64_t)v);
    } else {
        int64_t iv = 0;
        if (dict_key_int_value(v, &iv)) v = iv;
        h = mix64((uint64_t)v);
    }
    // 0.281：单次 mix64 已是全雪崩双射，第二次纯浪费。
    return (int64_t)(h ? h : 1);
}

/* hash() 内置函数和字典键共用同一套哈希，保证同值同哈希。 */
int64_t pa_hash_value(int64_t kind, int64_t v) { return dict_hash_value(kind, v); }

int64_t pa_hash_f64(double v) {
    int64_t bits;
    memcpy(&bits, &v, sizeof bits);
    return dict_hash_value(2, bits);
}

int dict_key_eq(int64_t kind, int64_t a, int64_t b) {
    if (kind == 1) return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
    if (kind == 2) {
        double x, y;
        memcpy(&x, &a, sizeof x);
        memcpy(&y, &b, sizeof y);
        return x == y;
    }
    if (a == b) return 1;
    if (kind == 0 || kind == 3 || kind == DICT_KEY_RAW_OR_BIG) {
        int64_t iv = 0, jv = 0;
        if (dict_key_int_value(a, &iv) && dict_key_int_value(b, &jv) && iv == jv) return 1;
    }
    if (kind == 3) {
        double da = 0.0, db = 0.0;
        int fa = dict_key_float_box(a, &da);
        int fb = dict_key_float_box(b, &db);
        if (fa || fb) {
            if (fa && fb) return da == db;
            double d = fa ? da : db;
            int64_t other = fa ? b : a;
            int64_t iv = 0;
            if (dict_key_int_value(other, &iv)) return d == (double)iv;
            PyAdamasBig* big = dict_big_key(other);
            return big && pa_big_cmp_f64(big, d) == 0;
        }
        /* 未知键域：两边都是堆字符串时按内容比（与 dict_hash_value 的
           kind==3 分派配套）；两个用户类实例按 __eq__ 槽分派（0.435）。 */
        if (dict_key_is_heap_str(a) && dict_key_is_heap_str(b))
            return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
        if (dict_key_is_instance(a) && dict_key_is_instance(b))
            return dict_instance_eq(a, b);
        return 0;
    }
    if (kind == DICT_KEY_RAW_OR_BIG) {
        if (dict_key_is_heap_str(a) && dict_key_is_heap_str(b))
            return pa_str_eq((PyAdamasStr*)a, (PyAdamasStr*)b) != 0;
        PyAdamasBig* x = dict_big_key(a);
        PyAdamasBig* y = dict_big_key(b);
        if (x && y) return pa_big_eq(x, y);
        if (x || y) {
            /* 一边 big 一边 raw：按数值比（与上面的哈希口径配套）。 */
            PyAdamasBig* big = x ? x : y;
            int64_t raw = x ? b : a;
            int64_t bv = 0;
            return dict_big_fits_i64(big, &bv) && bv == raw;
        }
        return 0;
    }
    return 0;
}

/* 跨键种类的键比较（两个表的 key_kind 不同）：raw(3) 覆盖堆字符串与类实例，
   raw-or-big(9) 再覆盖 BigInt 与同值裸整数。后者只在至少一侧声明了 big
   键域时启用，避免把普通整数键误当堆指针探针。 */
static int dict_key_eq_cross(PyAdamasDict* a, PyAdamasDict* b, int64_t x, int64_t y) {
    if (dict_key_eq(3, x, y)) return 1;
    if (a->key_kind != DICT_KEY_RAW_OR_BIG && b->key_kind != DICT_KEY_RAW_OR_BIG)
        return 0;
    return dict_key_eq(DICT_KEY_RAW_OR_BIG, x, y);
}

/* 类 key：__hash__ / __eq__ 的 vtable 槽在编译期分配好，槽里是生成的
   普通方法（self 在 %rdi，__eq__ 的 other 在 %rsi）。只有类同时实现了
   两个 dunder 时调用方才会把槽号传进来。 */
static int64_t dunder_call1(void* obj, int64_t slot) {
    int64_t* vt = *(int64_t**)obj;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*))(uintptr_t)fn)(obj);
}

static int64_t dunder_call2(void* a, int64_t b, int64_t slot) {
    int64_t* vt = *(int64_t**)a;
    int64_t fn = vt[slot];
    if (fn <= 0) return 0;
    return ((int64_t(*)(void*, int64_t))(uintptr_t)fn)(a, b);
}

static int64_t dict_hash_key(PyAdamasDict* d, int64_t key) {
    if (d->hash_slot >= 0) {
        int64_t h = dunder_call1((void*)key, d->hash_slot);
        return h ? h : 1;
    }
    return dict_hash_value(d->key_kind, key);
}

/* 标量键（int / float-raw / str）的内联哈希：绕过 dict_hash_value 的多分支
   分派 + call/ret。30_set 的 set[int] 重建与 29_dict 的 str 关键字建表都是
   「每 entry 一次哈希」，分派本身曾占 dict_set 总耗时的 11%（int 键走最后一个
   else 分支，前面的 5 次 kind 比较全是白付的）。冷门域仍回落到 dict_hash_key。 */
static inline __attribute__((always_inline))
int64_t dict_hash_key_inline(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(d->hash_slot < 0, 1)) {
        int64_t k = d->key_kind;
        /* Small nonnegative words are never heap keys (pa_unknown_is_heap).
           Avoid the two string/instance probes for untyped scalar maps. Keep
           diagnostic probe counts and the ordinary hash/eq hooks intact. */
        if (k == 0 && (uint64_t)key >= 65536) {
            int64_t iv = 0;
            if (pa_any_int_box_value(key, &iv)) {
                int64_t h = (int64_t)mix64((uint64_t)iv);
                return h ? h : 1;
            }
        }
        if (__builtin_expect(k == 0, 1) ||
            (k == 3 && (uint64_t)key < 65536 && !pa_any_stats_on)) {
            int64_t h = (int64_t)mix64((uint64_t)key);
            return h ? h : 1;
        }
        if (k == 1) {
            PyAdamasStr* s = (PyAdamasStr*)(uintptr_t)key;
            int64_t h = s->chash;
            if (__builtin_expect(h == 0, 0)) h = dict_str_hash(s);
            return h;
        }
    }
    return dict_hash_key(d, key);
}

/* always_inline：探测循环每步都调它。新增 dict_lookup_place 后 gcc 的
   内联预算把它 outline 成公共函数（两处调用共享），wordfreq 实测每次
   探测多一层 call/ret，指令 +6.3%。强制内联恢复紧探测循环（0.285）。 */
static inline __attribute__((always_inline))
int dict_key_matches(PyAdamasDict* d, int64_t a, int64_t b) {
    if (d->eq_slot >= 0) return dunder_call2((void*)a, b, d->eq_slot) != 0;
    return dict_key_eq(d->key_kind, a, b);
}

/* ── 索引槽编码（32 位）────────────────────────────────────────────
   bit 0..23：entry 下标 + 1（0 = 空槽）
   bit 24..31：hash 标签（hash >> 56）
   0xFFFFFFFF：删除留下的墓碑（不会与合法槽冲突：下标上限 2^24-2）

   标签让探测在**不读 entry** 的情况下排除绝大多数冲突：entries 是
   32B/项、跨多条缓存行，而一次索引探测只有 4B。插入路径上探测到的
   每个非空槽都是冲突（新键不可能命中），标签误命中率只有 1/256，
   省掉的 entry 载入就是这条路径的主要收益。索引槽仍是 4B，内存不变。 */
#define DICT_IDX_MASK 0xFFFFFFu
#define DICT_IDX_TOMB ((int32_t)-1)

static inline int32_t dict_idx_hash_tag(int64_t hash) {
    return (int32_t)((uint64_t)hash >> 56);
}
static inline int32_t dict_idx_make(int64_t hash, int64_t e) {
    return (int32_t)(((uint32_t)dict_idx_hash_tag(hash) << 24) | (uint32_t)(e + 1));
}
static inline int64_t dict_idx_entry(int32_t slot) {
    return (int64_t)((uint32_t)slot & DICT_IDX_MASK) - 1;
}
static inline int dict_idx_tag_eq(int32_t slot, int64_t hash) {
    return ((uint32_t)slot >> 24) == (uint32_t)dict_idx_hash_tag(hash);
}

/* 索引表里找到 key 的 entry 下标；找不到返回 -1。墓碑槽跳过。 */
static int64_t dict_lookup(PyAdamasDict* d, int64_t key, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && dict_key_matches(d, d->entries[e].key, key))
                return e;
        }
        i = (i + 1) & mask;
    }
}

/* 0.285：查找与可写槽一次探测完成。set 原来先 dict_lookup 找已有
   key，未命中再 dict_place_slot 从同一 hash 重新探测找空槽/墓碑 ——
   新键插入走两遍探测链。这里合并：探测路上顺带记第一个墓碑，命中
   返回 entry，未命中把可写槽写进 *place（与 dict_place_slot 逐位
   一致：优先链上第一个墓碑，否则第一个空槽）。reindex 会重建索引，
   调用方须在 reindex 后重算 place。 */
static int64_t dict_lookup_place(PyAdamasDict* d, int64_t key, int64_t hash,
                                 int64_t* place) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) {
            *place = tomb >= 0 ? tomb : i;
            return -1;
        }
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            int64_t e = dict_idx_entry(slot);
            if (d->entries[e].hash == hash && dict_key_matches(d, d->entries[e].key, key))
                return e;
        } else if (slot == DICT_IDX_TOMB && tomb < 0) {
            tomb = i;
        }
        i = (i + 1) & mask;
    }
}

/* 找可写槽：优先复用探测链上的第一个墓碑，没有墓碑就用第一个空槽。
   调用前保证索引表至少有一个空槽（见 pa_dict_set 的装载检查）。 */
static int64_t dict_place_slot(PyAdamasDict* d, int64_t hash) {
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)hash & (uint64_t)mask);
    int64_t tomb = -1;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return tomb >= 0 ? tomb : i;
        if (slot == DICT_IDX_TOMB && tomb < 0) tomb = i;
        i = (i + 1) & mask;
    }
}

/* 清空索引表：只清活项占用的槽。icap 远大于 len 时逐项探测回自己的槽，
   避免每次 clear 都 memset 峰值容量（P2 clear_peak：65536 槽的表清空后
   反复插一项再清空，每一轮都按历史峰值清 256 KiB）。要求 itomb == 0：
   墓碑没有登记的坐标，有墓碑时退回整表清零。槽链完整，探测必命中；
   order 容量 >= len，清空前可以当临时数组存槽位（随后 ord_len 归零）。 */
static void dict_index_clear_sparse(PyAdamasDict* d) {
    int64_t mask = d->icap - 1;
    int64_t n = 0;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        int64_t s = (int64_t)((uint64_t)d->entries[e].hash & (uint64_t)mask);
        int64_t steps = 0;
        while (d->index[s] == DICT_IDX_TOMB || dict_idx_entry(d->index[s]) != e) {
            if (++steps > d->icap) panic_c("dict index corrupted");
            s = (s + 1) & mask;
        }
        d->order[n++] = (int32_t)s;
    }
    for (int64_t i = 0; i < n; ++i) d->index[d->order[i]] = 0;
}

/* 重建索引表：顺着插入顺序链表扫存活项，顺带清掉墓碑。 */
static void dict_reindex(PyAdamasDict* d, int64_t nicap) {
    if (nicap < 8) nicap = 8;
    if (nicap != d->icap) {
        if (pa_gc_mark_active()) pa_gc_defer_free(d->index); else free(d->index);
        d->index = (int32_t*)calloc((size_t)nicap, sizeof(int32_t));
        if (!d->index) panic_c("out of memory");
        d->icap = nicap;
    } else {
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    }
    d->itomb = 0;
    int64_t mask = d->icap - 1;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        int64_t h = d->entries[e].hash;
        int64_t s = (int64_t)((uint64_t)h & (uint64_t)mask);
        while (d->index[s]) s = (s + 1) & mask;
        d->index[s] = dict_idx_make(h, e);
    }
}

/* 批量插入前的预留：entries/order 容量与 index 装载容量一次到位。
   30_set 每轮 set(T) 从 64 元素列表重建：不预留时 icap 走 8→16→32→64→128
   四次 reindex，累计多探测 ~78 次（比 64 次真实插入还多）；预留后零 reindex。
   icap 必须是 2 的幂（掩码探测），n 按 2/3 装载算槽数并留 1 个空槽。 */
static void dict_reserve(PyAdamasDict* d, int64_t n) {
    if (n <= 0) return;
    if (n > d->cap) {
        int64_t ncap = d->cap > 0 ? d->cap : 8;
        while (ncap < n) ncap *= 2;
        /* 索引槽只留 24 位存 entry 下标（见 DICT_IDX_MASK）；
           idx+1 最大 0xFFFFFF 会与 tag=0xFF 的墓碑编码撞车，故留一格。 */
        if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
        PyAdamasDictEntry* ne =
            (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
        int32_t* no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
        if (!ne || !no) panic_c("out of memory");
        d->entries = ne;
        d->order = no;
        d->cap = ncap;
    }
    int64_t need = n + n / 2 + 1;
    int64_t nic = d->icap > 0 ? d->icap : 8;
    while (nic < need) nic *= 2;
    if (nic > d->icap) {
        /* dst 可能已有条目（pa_dict_update 对非空表直接调用这里）：
           扩容必须把旧条目重哈希进新表。只 calloc 新表会让旧键全部
           查不到 —— set 并集会出现重复元素（504_container_methods）。 */
        dict_reindex(d, nic);
    }
}

/* 把 e 从字典里摘掉：双向链表摘链、索引槽置墓碑、entry 挂空闲链。
   不碰引用计数——key/value 的释放由调用方按所有权处理。 */
static void dict_erase(PyAdamasDict* d, int64_t e) {
    int32_t prev = d->entries[e].prev;
    int32_t next = d->entries[e].next;
    if (prev >= 0)
        d->entries[prev].next = next;
    else
        d->head = next;
    if (next >= 0)
        d->entries[next].prev = prev;
    else
        d->tail = prev;
    int64_t mask = d->icap - 1;
    int64_t s = (int64_t)((uint64_t)d->entries[e].hash & (uint64_t)mask);
    int64_t steps = 0;
    while (d->index[s] == DICT_IDX_TOMB || dict_idx_entry(d->index[s]) != e) {
        if (++steps > d->icap) panic_c("dict index corrupted");
        s = (s + 1) & mask;
    }
    d->index[s] = DICT_IDX_TOMB;
    ++d->itomb;
    --d->len;
    d->ord_len = -1;
    d->entries[e].hash = 0;
    d->entries[e].key = d->free_head;
    d->free_head = e;
}

/* 0.302：entry 写入探针。own==2 的键/值若是堆指针就置 saw_heap（sticky，
   只置不清）。标量只做两次比较、不写内存 —— 0.283 的 STLF 教训：不要每
   set 必写标志形成循环携带 store→load 依赖。探针与 dec_unknown 共用
   pa_unknown_is_heap（rt_core.c），判定逐位一致：写入时探针说 0 的值，
   销毁时 pa_own_dec(2,·) 必然空操作，跳过链游不会漏释放。 */
static inline __attribute__((always_inline))
void dict_note_heap(PyAdamasDict* d, int64_t key, int64_t val) {
    if (d->saw_heap) return;
    if (d->key_own == 2 && pa_unknown_is_heap(key)) { d->saw_heap = 1; return; }
    if (d->val_own == 2 && pa_unknown_is_heap(val)) d->saw_heap = 1;
}

/* Private insert-only maps do not expose ordered iteration or deletion.
   The index still stores entry numbers; the payload needs no prev/next. */
typedef struct { int64_t hash, key, val; } DenseEntry;
_Static_assert(sizeof(DenseEntry) == 24, "dense string map layout");

static inline DenseEntry* map_rows(PyAdamasDict* d) {
    return (DenseEntry*)d->entries;
}

void dict_destroy(void* p) {
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->packed_keys) {
        for (int32_t j=0; j<d->nent; ++j)
            if (map_rows(d)[j].key > 0) pa_rc_dec((void*)(uintptr_t)map_rows(d)[j].key);
        /* Promoted tables have more than 64 entries on growth. Do not
           hand the arena to the ordinary order-buffer cache. */
        pa_text_release((PaTextArena*)d->order);
        d->order = NULL;
        d->packed_keys = 0;
        d->cap = 0;
        return;
    }
    // 0.285：标量键值（own==0）没有 RC 可做，整条链_walk 跳过 ——
    // rec_memo 的 dict[int,int] 每轮销毁 25 项，链游是循环携带指针
    // 追逐，占运行时 11.6%。缓冲仍由 dict_pool_put 处置。
    if (d->key_own == 0 && d->val_own == 0) return;
    // 0.302：own==(2,2) 且从未存过堆值 —— 全部 entry 是标量，无 RC 可做。
    // rec_memo 的模块级 memo={} 推成 dict[unknown,unknown]，0.285 的
    // (0,0) 跳过从不命中，每轮 25 项白走链游 + 探测（dict_destroy 13%）。
    if (d->key_own == 2 && d->val_own == 2 && !d->saw_heap) return;
    /* ord_len == len 时 order[] 是存活项的完整快照：按数组独立加载，
       比沿 next 链逐项追逐少一串依赖加载（小字典收益明显）。 */
    if (d->ord_len == d->len) {
        for (int64_t i = 0; i < d->len; ++i) {
            PyAdamasDictEntry* e = &d->entries[d->order[i]];
            pa_own_dec(d->key_own, e->key);
            pa_own_dec(d->val_own, e->val);
        }
        return;
    }
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        pa_own_dec(d->key_own, e.key);
        pa_own_dec(d->val_own, e.val);
    }
    // 0.281：缓冲不在此 free —— dict_pool_put 决定保留（小 dict）
    // 还是释放（大 dict）。GC 清扫走 gc_free_body 自己 free，不经这里。
}

void dict_gc_release(void* p) {
    PyAdamasDict* d = (PyAdamasDict*)p;
    if (d->key_own == 0 && d->val_own == 0) return;
    // 0.302：同 dict_destroy —— 纯标量的 unknown dict 无引用可 unref。
    if (d->key_own == 2 && d->val_own == 2 && !d->saw_heap) return;
    if (d->ord_len == d->len) {
        for (int64_t i = 0; i < d->len; ++i) {
            PyAdamasDictEntry* e = &d->entries[d->order[i]];
            pa_own_gc_unref(d->key_own, e->key);
            pa_own_gc_unref(d->val_own, e->val);
        }
        return;
    }
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        pa_own_gc_unref(d->key_own, e.key);
        pa_own_gc_unref(d->val_own, e.val);
    }
}

/* ──字典形状快照 ────────────────────────────────────────────────
   str 快入口原先每次调用都现场判 5 个形状字段（key_kind / key_own /
   val_own / hash_slot / eq_slot），占 pa_dict_bump_str 全部 Ir 的 15%
   （词频负载 4.8M 次调用）。形状只在「建表」和「pa_dict_update 升 own」
   两处变化，其余路径只读，所以在这里算好存进 d->flags，快入口一条 test 就够。
   热路径读到的 flags 与现场判定逐位等价 —— 不改变任何语义。 */
static inline __attribute__((always_inline))
void dict_refresh_flags(PyAdamasDict* d) {
    int32_t keep = d->flags & DICT_F_MARKS;
    int32_t f = 0;
    if (d->key_kind == 1 && d->hash_slot < 0 && d->eq_slot < 0) {
        f = DICT_F_STRKEY;
        if (d->key_own == 1 && d->val_own == 0) f |= DICT_F_STRMAP;
    }
    d->flags = f | keep;
}
void pa_dict_mark_flags(void* v, int64_t bits) {
    if (!v) return;
    PyAdamasDict* d = (PyAdamasDict*)v;
    d->flags |= (int32_t)(bits & DICT_F_MARKS);
}
PyAdamasDict* pa_dict_new(int64_t key_kind, int64_t key_own, int64_t val_own,
                        int64_t hash_slot, int64_t eq_slot) {
    if ((key_kind < 0 || key_kind > 3) && key_kind != DICT_KEY_RAW_OR_BIG)
        panic_c("invalid dict key kind");
    if (key_own < 0 || key_own > 2 || val_own < 0 || val_own > 2)
        panic_c("invalid dict ownership kind");
    PyAdamasDict* d;
    /* 可证不成环的 dict[str, 标量]（含 set[str]）：str 键是叶子、值是标量，
       任何环都回不到本表。按 LEAF 分配 —— 不进 GC 堆链/新生代，省掉
       rc_link/rc_unlink 的链操作，但保留 rc_index（unknown 探针要识别）。
       形状一旦变化（pa_dict_update 升级 own / 设 default_factory）由
       pa_rc_track 重新入链。gc_leaf_mode=0（保守 GC）时退回 tracked。 */
    if (key_kind == 1 && key_own <= 1 && val_own == 0) {
        d = (PyAdamasDict*)rc_alloc_leaf((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                         dict_gc_release, PYADAMAS_RC_DICT);
    } else {
        d = (PyAdamasDict*)rc_alloc((int64_t)sizeof(PyAdamasDict), dict_destroy,
                                    dict_gc_release, PYADAMAS_RC_DICT);
    }
    if (d->entries) {
        // 池命中且缓冲保留（0.281）：cap/icap 是上一世高水位，零 malloc、
        // 零增长。状态重置 + index 清零即可复用；entries 陈旧内容只会被
        // 新插入覆盖（nent=0、free_head=-1、index 全 0，读不到旧值）。
        d->len = 0;
        d->ord_len = 0;
        d->nent = 0;
        d->itomb = 0;
        d->free_head = -1;
        d->head = -1;
        d->tail = -1;
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    } else {
        d->len = 0;
        d->cap = 8;
        d->icap = 8;
        d->ord_len = 0;
        d->nent = 0;
        d->itomb = 0;
        d->free_head = -1;
        d->head = -1;
        d->tail = -1;
        d->entries = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * 8);
        d->order = (int32_t*)malloc(sizeof(int32_t) * 8);
        d->index = (int32_t*)calloc(8, sizeof(int32_t));
        if (!d->entries || !d->order || !d->index) panic_c("out of memory");
    }
    d->key_kind = key_kind;
    d->key_own = key_own;
    d->val_own = val_own;
    d->version = 0;
    d->hash_slot = hash_slot;
    d->eq_slot = eq_slot;
    d->default_factory = 0;
    d->packed_keys = 0;
    // 空表无堆 entry（池命中时 payload 已被 memset 清零，这里显式归零）。
    d->saw_heap = 0;
    d->flags = 0;
    /* 形状只在建表和升 own 时变，这里一次性算好 str 快入口的判据。 */
    dict_refresh_flags(d);
    return d;
}

/* 调用方已经把 key/value 的「入表引用」retain 好；更新已有 key 时
   释放这份多余的新 key 引用，字典继续保留原来的 key 对象。 */
void pa_dict_set(PyAdamasDict* d, int64_t key, int64_t val) {
    /* 动态整数盒作为键时规范化为普通整数。否则 int 键域
       （key_own=0）会把盒指针当键存下，盒释放后留下悬空键；unknown
       键域（key_own=2）则要释放调用方转交的那份盒引用。 */
    {
        int64_t iv = 0;
        if (d->hash_slot < 0 && d->eq_slot < 0 &&
            (d->key_kind == 0 || d->key_kind == 3 ||
             d->key_kind == DICT_KEY_RAW_OR_BIG) &&
            pa_any_int_box_value(key, &iv)) {
            int64_t old = key;
            key = iv;
            pa_own_dec(d->key_own, old);
        }
    }
    pa_gc_insert_barrier(key);   /* 插入屏障：标记期新键/值标灰（0.330） */
    pa_gc_insert_barrier(val);
    // 插入与覆盖两条路径都从这里走，统一探针（覆盖时旧值已 dec，新值
    // 可能是堆；键对象沿用插入时已探针的原 key）。
    dict_note_heap(d, key, val);
    int64_t h = dict_hash_key_inline(d, key);
    /* 初值只为满足 -Wmaybe-uninitialized：dict_lookup_place 未命中时必写。 */
    int64_t place = 0;
    int64_t e = dict_lookup_place(d, key, h, &place);
    if (e >= 0) {
        /* Publish before either release. A destructor can read, clear, or
           resize this same dictionary; never revisit the entry afterwards. */
        int64_t old = d->entries[e].val;
        int key_kind = d->key_own, val_kind = d->val_own;
        d->entries[e].val = val;
        pa_own_dec(key_kind, key);
        pa_own_dec(val_kind, old);
        return;
    }
    // 索引按 2/3 装载（含墓碑）重建。活键过半时一并扩容，否则原地清墓碑。
    // 否则活键贴近 2/3 的滑窗（如 5460/8192）每次插删都要重建整张表。
    if ((d->len + d->itomb + 1) * 3 >= d->icap * 2) {
        int64_t nic = d->icap;
        if ((d->len + 1) * 3 >= d->icap * 2) {
            /* 小表一次跳到 64：16 项关键字字典（词频负载的稳态形状）的装载率
               从 0.5 降到 0.25 —— 词频负载实测探测次数均值 2.0 → 1.2（每次命中
               少走一遍 11 条指令的探测体）。池复用后稳态就是 64，索引表 256B。 */
            nic = d->icap * 2 < 64 ? 64 : d->icap * 2;
        } else if (d->len * 2 >= d->icap) {
            /* 墓碑触发且存活项过半：原地清墓碑腾不出足够余量，一并翻倍。 */
            nic = d->icap * 2;
        }
        dict_reindex(d, nic);
        place = dict_place_slot(d, h);
    }
    d->version++;   /* 新键插入：键集合变了 */
    int64_t idx;
    if (d->free_head >= 0) {
        idx = d->free_head;
        d->free_head = d->entries[idx].key;
    } else {
        if (d->nent == d->cap) {
            int64_t ncap = d->cap ? d->cap * 2 : 8;
            if (ncap > (int64_t)DICT_IDX_MASK - 1) panic_c("dict too large");
            PyAdamasDictEntry* ne;
            int32_t* no;
            if (pa_gc_mark_active()) {
                /* 0.705：标记期不能用 realloc —— 后台标记线程可能正读 entries。 */
                ne = (PyAdamasDictEntry*)malloc(sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)malloc(sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
                memcpy(ne, d->entries, sizeof(PyAdamasDictEntry) * (size_t)d->cap);
                memcpy(no, d->order, sizeof(int32_t) * (size_t)d->cap);
                pa_gc_defer_free(d->entries);
                pa_gc_defer_free(d->order);
            } else {
                ne = (PyAdamasDictEntry*)realloc(d->entries, sizeof(PyAdamasDictEntry) * (size_t)ncap);
                no = (int32_t*)realloc(d->order, sizeof(int32_t) * (size_t)ncap);
                if (!ne || !no) panic_c("out of memory");
            }
            d->entries = ne;
            d->order = no;
            d->cap = ncap;
        }
        idx = d->nent++;
    }
    d->entries[idx].hash = h;
    d->entries[idx].key = key;
    d->entries[idx].val = val;
    d->entries[idx].prev = d->tail;
    d->entries[idx].next = -1;
    if (d->tail >= 0)
        d->entries[d->tail].next = (int32_t)idx;
    else
        d->head = (int32_t)idx;
    d->tail = (int32_t)idx;
    if (d->ord_len >= 0) {
        d->order[d->ord_len++] = (int32_t)idx;
    }
    ++d->len;
    if (d->index[place] == DICT_IDX_TOMB) --d->itomb;
    d->index[place] = dict_idx_make(h, idx);
}

/* default_factory 的编码与 lower_collections 保持一致。这里只实现内置
   零参数工厂；任意 callable 需要运行期闭包调用协议，另行处理。 */
static int64_t dict_make_default(PyAdamasDict* d) {
    switch (d->default_factory) {
        case 1: /* int */
        case 2: /* float：0.0 的位模式就是 0 */
        case 3: /* bool */
            return 0;
        case 4: /* str */
            return (int64_t)str_new("", 0);
        case 5: /* list：元素类型未知（kind 2，释放走注册表） */
            return (int64_t)pa_list_new(0, 2);
        case 6: /* dict：键值类型未知 */
            return (int64_t)pa_dict_new(3, 2, 2, -1, -1);
        case 7: /* set：复用 dict，值恒为 0 */
            return (int64_t)pa_dict_new(3, 2, 0, -1, -1);
        case 8: /* tuple：pyadamas 用 list 表示元组 */
            return (int64_t)pa_list_new(0, 2);
        default:
            pa_raise_c("TypeError", "defaultdict factory is not callable");
    }
}

void pa_dict_set_default_factory(PyAdamasDict* d, int64_t factory) {
    d->default_factory = factory;
    /* 工厂可能往表里塞堆值（list/dict/set/tuple），表不再保证叶子形状。 */
    if (factory) pa_rc_track(d);
}

int64_t pa_dict_try_get(PyAdamasDict* d, int64_t key, int64_t* out) {
    int64_t hash = dict_hash_key_inline(d, key);
    /* Identity is sufficient for the first probe only in the raw-word
       domains. Never bypass a user equality slot or float NaN semantics. */
    if (d->eq_slot < 0 && (d->key_kind == 0 || d->key_kind == 3)) {
        int32_t slot = d->index[(uint64_t)hash & (d->icap - 1)];
        if (!slot) return 0;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, hash)) {
            const PyAdamasDictEntry* entry = &d->entries[dict_idx_entry(slot)];
            if (entry->hash == hash && entry->key == key) {
                *out = entry->val;
                return 1;
            }
        }
    }
    int64_t e = dict_lookup(d, key, hash);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}

int64_t pa_dict_get(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e < 0) {
        if (d->default_factory) {
            /* 新值交给 dict 持有；key 是调用方借来的，入表前补引用。 */
            int64_t val = dict_make_default(d);
            pa_own_inc(d->key_own, key);
            pa_dict_set(d, key, val);
            return val; /* 和已有 key 一样返回 dict 内部的借用值 */
        }
        pa_raise_c("KeyError", "key not found");
    }
    return d->entries[e].val;
}

int64_t pa_dict_contains(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    return dict_lookup(d, key, h) >= 0 ? 1 : 0;
}


/* ── R4b：dict[str, 标量]/set[str] 专用快入口（PYADAMAS_INLINE_STRDICT，
   默认开，=0 回退）───────────────────────────────────────────────────
   =0 时生成代码根本不引用这些符号，链接产物与 asm 与默认化前逐字节不变。
   默认开时 codegen 把 DictGet/DictSet/DictContains/DictTryGet/GetOr/
   GetOpt 的调用目标换成下面几个入口，把「chash 命中 → 开放寻址探测 →
   字符串内容比较」做进一条不经过 dict_hash_value / dict_key_eq / pa_str_eq
   三层分派的直线路径。
   正确性口径：只有 key_kind==1（str 键域）且没有类 key 的 __hash__ 槽
   （hash_slot<0）才走快探测；set 还要求 key_own==1 / val_own==0（dict[str,
   标量] 的形状）且增量标记关（写屏障恒为 no-op 的条件，与 list.append
   内联快路径同一判据）。其余一律回落通用入口 —— 语义与 pa_dict_* 逐位
   相同。探测/相等判定与 dict_lookup / dict_key_eq 一致：
     - 索引槽编码（entry 下标 + hash 标签）、0 空槽、-1 墓碑全照旧；
     - 字符串相等先比 len；len<=7 逐字节（SSO 区与字面量字符区都只保证
       len 字节可读，不能整字读）；len==8 一次 8 字节比较（两种分配都保证
       len+1 字节可读）；更长退回 pa_str_eq。
   哈希用 s->chash（首次未算时调 dict_str_hash 写回，与通用路径同一份）。 */
/* 等长（调用方已保证 a->len == b->len）str 的内容比较。
 len<=8 走定型的 4 字节前缀 + 4 字节后缀：两者重叠覆盖全部字节
   （len=4..8 都恰好覆盖），SSO 字符区与字面量字符区都只保证 len 字节可读，
   所以不整字读；n<4 用 2/1 字节精确读。更长退回 pa_str_eq。 */
static inline __attribute__((always_inline))
int strdict_eq_len(PyAdamasStr* a, PyAdamasStr* b) {
    int64_t n = a->len;
    const unsigned char* x = (const unsigned char*)a->data;
    const unsigned char* y = (const unsigned char*)b->data;
    if (n <= 8) {
        if (n >= 4) {
            uint32_t u, v;
            memcpy(&u, x, 4);
            memcpy(&v, y, 4);
            if (u != v) return 0;
            memcpy(&u, x + n - 4, 4);
            memcpy(&v, y + n - 4, 4);
            return u == v;
        }
        if (n == 0) return 1;
        if (n == 1) return x[0] == y[0];
        uint16_t u, v;
        memcpy(&u, x, 2);
        memcpy(&v, y, 2);
        if (u != v) return 0;
        return n == 2 || x[2] == y[2];
    }
    return pa_str_eq(a, b) != 0;
}


/* 与 dict_lookup 同构的探测，三处收紧：

   1. 键相等先比**指针身份**（同一对象必等），不等再比长度/内容 —— 词频这类
      「同一批 key 对象反复查」的形状下，命中路径省掉 entry hash 比较与
      整个内容比较分支；
   2. **不再读 entry 的 hash 字段**：字符串内容相等才是权威判据，索引槽上的
      8 位 hash 标签已把误命中率压到 1/256，en->hash == hash 只是给真正的命中
      白付一条 load + cmp；
   3. hash 由调用方从 s->chash 直接取（原 path 每次都过一个 strdict_hash 包装）。

   返回值：>= 0 命中 entry 下标；-1 未命中（调用方按各自语义回落）。 */
static inline __attribute__((always_inline))
int64_t strdict_probe(PyAdamasDict* d, PyAdamasStr* key) {
    int64_t h = key->chash;
    if (__builtin_expect(h == 0, 0)) h = str_hash_miss(key);
    int64_t mask = d->icap - 1;
    int64_t i = (int64_t)((uint64_t)h & (uint64_t)mask);
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return -1;
        if (slot != DICT_IDX_TOMB && dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            PyAdamasStr* o = (PyAdamasStr*)(uintptr_t)d->entries[e].key;
            if (__builtin_expect(o == key, 1)) return e;
            /* 等长才比内容；比较本身不调用外部函数（见 strdict_eq_len）。 */
            if (o->len == key->len && strdict_eq_len(o, key)) return e;
        }
        i = (i + 1) & mask;
    }
}

/* str 键域且无类 key 的 __hash__/__eq__ 槽：两个槽都要 -1，否则通用路径会
   调用户 dunder 比较，内容比较的语义就不再等价。
 判据由 d->flags 承载（dict_refresh_flags 在建表 / 升 own 时算好），
   5 次字段比较压成 1 条 test —— 与现场判定逐位等价。 */
#define STRDICT_FAST_KEY_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRKEY) != 0, 1))
/* set 的快路径额外要求 dict[str, 标量] 形状（key_own==1 / val_own==0）且
   不在增量标记期（写屏障恒为 no-op 的条件）。
   bump 的**命中**路径只做「整数加 + 原地写值」（val_own==0 ⇒ 写的是标量，
   不产生任何堆指针 store），所以不需要标记期守卫；插入/覆盖仍走通用入口，
   那里的 pa_gc_insert_barrier 照旧。 */
#define STRDICT_SET_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0 && pa_gc_incr_mark_fast == 0, 1))
#define STRDICT_BUMP_FAST_DOMAIN(d) \
    (__builtin_expect(((d)->flags & DICT_F_STRMAP) != 0, 1))

/* R4b：回落尾调用化（第二版，实测定型）───────────────────────────────
   第一版把判据写在函数第一行，但 GCC 仍把 prologue（5 个 push + 0x50 栈
   + canary）放在判据**之前**：命不中形状时要先还原再 jmp 通用入口，
   rec_memo 的 dict[int,int] 实测 25 Ir/set（docs/arch/28 §7.4(b)）。

   这里改成「guard 提前 return」的单函数形态，依靠 shrink-wrapping 把
   prologue 挪到 guard 之后：guard 命中走原来的直线快路径（指令逐条不变，
   没有多一次调用），guard 短路则是 cmp 链 + 一条尾 jmp 到 pa_dict_*。

   三处细节：
   * key_kind 放在判据首位 —— int/未注解 dict 第一个 cmp 就跳出（~4 Ir）；
   * 未命中后的二次回落（插入新键 / KeyError）在 prologue 之后，尾调到
     noinline 的小 miss 辅助函数，否则共享出口让 shrink-wrapping 失效；
   * set/bump 的 canary 是 prologue 的一部分（函数里没有任何栈缓冲，canary
     在这里没有防护价值），显式 no_stack_protector 才能让 guard 先于帧建立。 */

int64_t pa_dict_get_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e >= 0) return d->entries[e].val;
    return pa_dict_get(d, key);  /* 未命中/未判定：KeyError / defaultdict 工厂语义 */
}

int64_t pa_dict_contains_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_contains(d, key);
    return strdict_probe(d, (PyAdamasStr*)(uintptr_t)key) >= 0 ? 1 : 0;
}

int64_t pa_dict_try_get_str(PyAdamasDict* d, int64_t key, int64_t* out) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_try_get(d, key, out);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (e < 0) return 0;
    *out = d->entries[e].val;
    return 1;
}

int64_t pa_dict_get_or_str(PyAdamasDict* d, int64_t key, int64_t def) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_or(d, key, def);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : def;
}

int64_t pa_dict_get_opt_str(PyAdamasDict* d, int64_t key) {
    if (__builtin_expect(!STRDICT_FAST_KEY_DOMAIN(d), 0)) return pa_dict_get_opt(d, key);
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    return e >= 0 ? d->entries[e].val : 0;
}

static __attribute__((noinline)) void strdict_set_miss(PyAdamasDict* d, int64_t key,
                                                       int64_t val) {
    pa_dict_set(d, key, val);
}

__attribute__((no_stack_protector)) void pa_dict_set_str(PyAdamasDict* d, int64_t key,
                                                         int64_t val) {
    if (__builtin_expect(!STRDICT_SET_FAST_DOMAIN(d), 0)) {
        pa_dict_set(d, key, val);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        /* 与 pa_dict_set 命中路径逐位一致：释放调用方多给的一份 key
           引用（字典保留原 key 对象），原地覆盖值；val_own==0 所以旧值
           没有 RC 操作，version/order 不变。 */
        pa_own_dec(d->key_own, key);
        d->entries[e].val = val;
        return;
    }
    strdict_set_miss(d, key, val);   /* 未命中/未判定：通用插入路径 */
}

__attribute__((noinline))
static void strdict_bump_miss(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    pa_dict_bump(d, key, def, delta);
}

/* d[k] = d.get(k, def) + delta 的融合入口（cpp-final:src/opt/dict_bump.cpp 的形态）：
   命中路径只做「探测 + 整数加 + 写值」，与 pa_dict_bump 相同 —— val_own==0
   时旧值没有 RC 操作、没有状探针；未命中交回 pa_dict_bump（补 key 引用 +
   插入，语义完全复用）。bump 的命中路径本来就不碰写屏障，所以这里不需要
   增量标记守卫。 */
__attribute__((no_stack_protector)) void pa_dict_bump_str(PyAdamasDict* d, int64_t key,
                                                          int64_t def, int64_t delta) {
    if (__builtin_expect(!STRDICT_BUMP_FAST_DOMAIN(d), 0)) {
        strdict_bump_miss(d, key, def, delta);
        return;
    }
    int64_t e = strdict_probe(d, (PyAdamasStr*)(uintptr_t)key);
    if (__builtin_expect(e >= 0, 1)) {
        d->entries[e].val += delta;
        return;
    }
    strdict_bump_miss(d, key, def, delta);   /* 未命中/未判定：通用路径 */
}

/* An insert/update-only dict[str,int] cannot expose keys or their order.
   Promote only a dense leaf. Reuse the order allocation slot for the key
   arena. Common lookup and iteration never receive such a dictionary. */
static inline int map_promote(PyAdamasDict* d) {
    if (d->packed_keys) return 1;
    if (!pa_strvec_enabled || d->len < 64 || d->nent != d->len || d->itomb ||
        d->key_kind != 1 || d->key_own != 1 || d->val_own != 0 || d->default_factory ||
        d->hash_slot != -1 || d->eq_slot != -1 || pa_rc_atomic_enabled ||
        !(((PyAdamasRc*)d - 1)->marked & PYADAMAS_RC_LEAF)) return 0;
    DenseEntry* rows = malloc((size_t)d->cap * sizeof(*rows));
    if (!rows) return 0;
    for (int32_t j=0; j<d->nent; ++j) {
        PyAdamasDictEntry* e = d->entries+j;
        rows[j] = (DenseEntry){e->hash, e->key, e->val};
    }
    free(d->entries);
    d->entries = (PyAdamasDictEntry*)rows;
    free(d->order);
    d->order = NULL;
    d->packed_keys = 1;
    d->ord_len = -1;
    return 1;
}

/* Return the matching entry or the complement of the first vacant slot.
   No tombstones: deletion, iteration and escape disqualify the whole plan. */
static inline int map_equal(PyAdamasDict* d, int64_t i, PyAdamasStr* key, int64_t h) {
    DenseEntry* entry = map_rows(d)+i;
    if (entry->hash != h) return 0;
    PyAdamasStr tmp;
    PyAdamasStr* s = pa_text_read((PaTextArena*)d->order, entry->key, &tmp);
    return s == key || (s->len == key->len && strdict_eq_len(s,key));
}

static inline int64_t map_probe(PyAdamasDict* d, PyAdamasStr* key, int64_t h) {
    /* Cache the ordinal, not an address. Inserts never move ordinals.
       Compare content even on a cache hit: recycled pointers and collisions
       cannot be distinguished by address or hash alone. */
    int32_t previous = d->ord_len;
    if (previous >= 0 && map_equal(d, previous, key, h)) return previous;
    int64_t mask = d->icap-1;
    int64_t i = h & mask;
    for (;;) {
        int32_t slot = d->index[i];
        if (!slot) return ~i;
        if (dict_idx_tag_eq(slot, h)) {
            int64_t e = dict_idx_entry(slot);
            if (e != previous && map_equal(d, e, key, h)) {
                if (pa_probe_reuse_on) d->ord_len = (int32_t)e;
                return e;
            }
        }
        i = (i+1) & mask;
    }
}

static __attribute__((noinline,cold)) int64_t map_expand(PyAdamasDict* d, int64_t h) {
    int32_t* slots = calloc((size_t)d->icap*2, sizeof(*slots));
    if (!slots) panic_c("out of memory");
    free(d->index);
    d->index = slots;
    d->icap *= 2;
    for (int32_t j=0; j<d->nent; ++j) {
        int64_t hash = map_rows(d)[j].hash;
        slots[dict_place_slot(d,hash)] = dict_idx_make(hash,j);
    }
    return dict_place_slot(d,h);
}

static void map_insert(PyAdamasDict* d, PyAdamasStr* key, int64_t val, int64_t h, int64_t slot) {
    if ((d->len+1)*3 >= d->icap*2) slot = map_expand(d,h);
    if (d->nent == d->cap) {
        int64_t n = (int64_t)d->cap*2;
        if (n > DICT_IDX_MASK-1) panic_c("dict too large");
        DenseEntry* next = realloc(d->entries, sizeof(*next)*(size_t)n);
        if (!next) panic_c("out of memory");
        d->entries = (PyAdamasDictEntry*)next;
        d->cap = (int32_t)n;
    }
    int64_t word = (int64_t)(uintptr_t)key;
    if (pa_text_can_take(key)) {
        PaTextArena* a = pa_text_reserve((PaTextArena*)d->order, (size_t)key->len+1);
        if (a) {
            d->order = (int32_t*)a;
            word = pa_text_push(a,key->data,key->len,key->pub);
            pa_rc_dec(key);
        }
    }
    int32_t j = d->nent++;
    map_rows(d)[j] = (DenseEntry){h,word,val};
    if (pa_probe_reuse_on) d->ord_len = j;
    d->len++;
    d->version++;
    d->index[slot] = dict_idx_make(h,j);
}

void pa_strmap_set(PyAdamasDict* d, int64_t k, int64_t v) {
    if (!map_promote(d)) { pa_dict_set_str(d,k,v); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) map_insert(d,key,v,h,~i);
    else { map_rows(d)[i].val = v; pa_rc_dec(key); }
}

void pa_strmap_bump(PyAdamasDict* d, int64_t k, int64_t fallback, int64_t delta) {
    if (!map_promote(d)) { pa_dict_bump_str(d,k,fallback,delta); return; }
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    int64_t h = dict_str_hash(key);
    int64_t i = map_probe(d,key,h);
    if (i < 0) {
        pa_rc_inc(key);
        map_insert(d,key,(int64_t)((uint64_t)fallback+(uint64_t)delta),h,~i);
    } else map_rows(d)[i].val = (int64_t)((uint64_t)map_rows(d)[i].val+(uint64_t)delta);
}

static inline int64_t map_find(PyAdamasDict* d, int64_t k) {
    PyAdamasStr* key = (PyAdamasStr*)(uintptr_t)k;
    return map_probe(d,key,dict_str_hash(key));
}

int64_t pa_strmap_get(PyAdamasDict* d, int64_t k) {
    if (!d->packed_keys) return pa_dict_get_str(d,k);
    int64_t i = map_find(d,k);
    if (i < 0) pa_raise_c("KeyError", "key not found");
    return map_rows(d)[i].val;
}

int64_t pa_strmap_get_or(PyAdamasDict* d, int64_t k, int64_t fallback) {
    if (!d->packed_keys) return pa_dict_get_or_str(d,k,fallback);
    int64_t i = map_find(d,k);
    return i < 0 ? fallback : map_rows(d)[i].val;
}

int64_t pa_strmap_contains(PyAdamasDict* d, int64_t k) {
    return d->packed_keys ? map_find(d,k) >= 0 : pa_dict_contains_str(d,k);
}

/* order 是链表快照：删除会让它失效，下一次按序号访问时重建。遍历本身
   是 O(n)，这层重建不改变摊还代价，却让按序访问保持 O(1)。 */
static void dict_ensure_order(PyAdamasDict* d) {
    if (d->ord_len == d->len) return;
    int64_t i = 0;
    for (int32_t e = d->head; e >= 0; e = d->entries[e].next) {
        if (i >= d->cap) panic_c("dict order overflow");
        d->order[i++] = e;
    }
    if (i != d->len) panic_c("dict order mismatch");
    d->ord_len = d->len;
}

int64_t pa_dict_key_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order(d);
    return d->entries[d->order[i]].key;
}

int64_t pa_dict_val_at(PyAdamasDict* d, int64_t i) {
    if (i < 0 || i >= d->len) panic_c("dict iteration index out of range");
    dict_ensure_order(d);
    return d->entries[d->order[i]].val;
}

/* Numeric get uses the presence bit, never a sentinel in the payload.
   Hits are scalar; on a miss the caller lends an already dynamic default. */
int64_t pa_dict_get_scalar(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    if (pa_dict_try_get(d, key, &v)) {
        if (box >= 0) return pa_dynamic_scalar(v, box);
        pa_rc_inc_unknown(v);  /* borrowed reference hit */
        return v;
    }
    pa_rc_inc_unknown(fallback);
    return fallback;
}

/* Static optional references keep their null representation. */
int64_t pa_dict_get_opt(PyAdamasDict* d, int64_t key) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e >= 0) return d->entries[e].val;
    /* 0.953：动态值域（val_own==2）的缺失值是规范 None 盒，裸 0 表示整数 0。 */
    return d->val_own == 2 ? pa_dyn_none() : 0;
}

int64_t pa_dict_get_or(PyAdamasDict* d, int64_t key, int64_t def) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    return e >= 0 ? d->entries[e].val : def;
}

int own_to_list_kind(int64_t own) {
    return own == 1 ? 1 : (own == 0 ? 0 : 2);
}

PyAdamasList* pa_dict_keys(PyAdamasDict* d) {
    int kind = own_to_list_kind(d->key_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_key_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);  /* 0.303：种类即堆性 */
    }
    return out;
}

PyAdamasList* pa_dict_values(PyAdamasDict* d) {
    int kind = own_to_list_kind(d->val_own);
    PyAdamasList* out = pa_list_new(d->len, kind);
    for (int64_t i = 0; i < d->len; ++i) {
        int64_t v = pa_dict_val_at(d, i);
        pa_own_inc(kind, v);
        pa_list_append(out, v, kind);  /* 0.303 */
    }
    return out;
}

PyAdamasList* pa_dict_items(PyAdamasDict* d) {
    // 单元素 kind 无法同时表达 key/value 两类所有权：都为堆用 1，
    // 都非堆用 0，混合用 2（销毁时按注册表保守释放）。
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* out = pa_list_new(d->len, 1);
    // RAII：循环内每个 pa_list_new(tup) 都是 GC 分配点，out 只在 C 局部
    // 变量里，必须挂根 —— 作用域守卫管所有出口，不再手工配对 unpin。
    PA_PIN_SCOPE(out);
    for (int32_t i = d->head; i >= 0; i = d->entries[i].next) {
        PyAdamasDictEntry e = d->entries[i];
        PyAdamasList* tup = pa_list_new(2, tk);
        /* 0.303：tk==2 的短命元组用 heap2（不建位图，销毁走注册表）——
           按 own 传 0/1 会让 kind2 元组在首元素时分配位图，items 每对
           一次 alloc/free churn（dict_wordfreq 实测 +4.7%）。tk 0/1 时
           传准确种类，免探针。 */
        int th = tk == 2 ? 2 : tk;
        pa_own_inc(d->key_own, e.key);
        pa_list_append(tup, e.key, th);
        pa_own_inc(d->val_own, e.val);
        pa_list_append(tup, e.val, th);
        pa_list_append(out, (int64_t)tup, 1);  // tuple 的初始引用交给外层 list（0.303：堆提示 1）
    }
    PA_PIN_RELEASE(out);
    return out;
}

/* dict 相等：长度相同，且 a 的每个 (key,val) 在 b 里都能找到同样的 key
   和等值的 val。顺序无关，和 CPython 一致。chain 说明值怎么比。 */
int64_t chain_dict_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                      int64_t level) {
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    int kind = (level < len) ? chain[level] : 'x';
    /* 键种类不一致时**不能走查表**：`dict_hash_key_inline(b, ae.key)` 与
       `dict_lookup` 内部的键比较都按 **b 的 key_kind** 解释 a 的键 ——
       b 是 str 表（kind 1）而 a 的键是裸 int 时，会把整数当 PyAdamasStr*
       读 `s->chash`，**段错误**（基线 0.950 同样崩）。
       改成安全的 O(n²)：遍历 b 的链表，用 `dict_key_eq` 的 **raw(3) 模式**
       比键（它先做堆指针探测再按内容比，任何组合都不会越界解引用）。
       代价：跨种类比较是 n²，但它只发生在「两边 key_kind 不同」的罕见场景，
       同种类（绝大多数）仍走原来的哈希查表。 */
    /* 另外 a 是 big 键域（9）、b 是裸域（3）时也走线性比对：b 的哈希按
       指针算，查不到同值但不同地址的 BigInt。 */
    const int cross_kind = (b->key_kind != 3 && a->key_kind != b->key_kind) ||
                           (a->key_kind == DICT_KEY_RAW_OR_BIG && b->key_kind == 3);
    for (int32_t i = a->head; i >= 0; i = a->entries[i].next) {
        PyAdamasDictEntry ae = a->entries[i];
        int64_t e;
        if (cross_kind) {
            e = -1;
            for (int32_t j = b->head; j >= 0; j = b->entries[j].next) {
                if (dict_key_eq_cross(a, b, ae.key, b->entries[j].key)) { e = j; break; }
            }
        } else {
            e = dict_lookup(b, ae.key, dict_hash_key_inline(b, ae.key));
        }
        if (e < 0) return 0;
        if (!chain_elem_eq(kind, ae.val, b->entries[e].val, chain, len, level))
            return 0;
    }
    return 1;
}

int64_t pa_dict_eq(PyAdamasDict* a, PyAdamasDict* b, PyAdamasStr* chain) {
    return chain_dict_eq(a, b, (const uint8_t*)chain->data, chain->len, 0);
}

/* set 相等：只看键。set 复用 dict 的表（值恒 0），所以按 dict 的键来比。 */
int64_t chain_set_eq(PyAdamasDict* a, PyAdamasDict* b, const uint8_t* chain, int64_t len,
                     int64_t level) {
    (void)chain;
    (void)len;
    (void)level;
    if (a == b) return 1;
    if (!a || !b) return 0;
    if (a->len != b->len) return 0;
    /* 键种类不同直接不等 —— 否则下面用 b 的 key_kind 给 a 的裸键算 hash：
       b 是 str 表（kind 1）而 a 是裸 int 键时，会把整数当 PyAdamasStr*
       读 s->chash，**段错误**（实测 s: set = set(); s.add(1); s == {'a'}
       在 0.950/0.924/0.951 三版全崩）。

       关键：查表用的是 **b 的 key_kind**（dict_hash_key_inline(b, ...) 与
       dict_lookup 内部的键比较都按 b 的种类解释键）。所以只有 b 的种类
       能安全解释 a 的键时才查；b 是 raw(3) 走运行期探针，安全；
       其余情况种类必须一致，否则返回 0（既不崩，也符合「种类不同必不等」）。 */
    /* 同 chain_dict_eq：a 是 big 键域（9）而 b 是裸域（3）时也必须线性比。 */
    const int cross_kind = (b->key_kind != 3 && a->key_kind != b->key_kind) ||
                           (a->key_kind == DICT_KEY_RAW_OR_BIG && b->key_kind == 3);
    for (int32_t i = a->head; i >= 0; i = a->entries[i].next) {
        int64_t k = a->entries[i].key;
        if (cross_kind) {
            /* 同 chain_dict_eq：种类不同不能查表（会把裸 int 当 PyAdamasStr*），
               改成 raw(3) 模式的线性比对。 */
            int found = 0;
            for (int32_t j = b->head; j >= 0; j = b->entries[j].next)
                if (dict_key_eq_cross(a, b, k, b->entries[j].key)) { found = 1; break; }
            if (!found) return 0;
        } else if (dict_lookup(b, k, dict_hash_key_inline(b, k)) < 0) {
            return 0;
        }
    }
    return 1;
}

/* 0.952：集合的大小比较 = 子集/真子集关系（CPython 语义）。
   op：0 => <=，1 => <，2 => >=，3 => >。 */
int64_t pa_set_cmp(PyAdamasDict* a, PyAdamasDict* b, int64_t op) {
    const int64_t strict = (op == 1 || op == 3) ? 1 : 0;
    const int64_t want_super = (op == 2 || op == 3) ? 1 : 0;
    PyAdamasDict* small = want_super ? b : a;
    PyAdamasDict* big = want_super ? a : b;
    if (small->len > big->len) return 0;
    if (strict && small->len == big->len) return 0;
    PyAdamasList* ks = pa_dict_keys(small);
    if (!ks) return 1;
    int64_t ok = 1;
    for (int64_t i = 0; i < ks->len; ++i) {
        if (!pa_dict_contains(big, ks->data[i])) { ok = 0; break; }
    }
    pa_rc_dec(ks);
    return ok;
}

int64_t pa_set_eq(PyAdamasDict* a, PyAdamasDict* b) {
    return chain_set_eq(a, b, 0, 0, 0);
}

typedef enum { UPDATE_RAW, UPDATE_FLOAT, UPDATE_BOOL, UPDATE_I2F, UPDATE_NONE } UpdateEncoding;

static void dict_update_impl(PyAdamasDict* dst, PyAdamasDict* src, UpdateEncoding encoding) {
    if (dst == src || !src->len) return;
    // 所有权类别向源靠拢：两边不一致时统一升级为 2（unknown/混合），
    // 保证目标既有的键值也不会被按错误类别释放——kind 2 对整数是空操作。
    // 0.302：既有 entry 是按旧 own retain 的。1->2 升级时表里已持有从未
    // 探针过的堆引用（own==1 路径不探针），必须保守置 saw_heap，否则销毁
    // 跳过链游会漏释放。0->2 升级表里只有标量，无需置位。src 的新 entry
    // 走 pa_dict_set 探针。空表（len==0，墓碑不在链上）无需置位。
    int ok = dst->key_own, ov = dst->val_own;
    if (src->key_own != dst->key_own) dst->key_own = 2;
    if (src->val_own != dst->val_own) dst->val_own = 2;
    /* own 升级到 2 后可能收堆值：叶子 dict 必须重新入 GC 堆链。 */
    if (dst->key_own != ok || dst->val_own != ov) {
        pa_rc_track(dst);
        dict_refresh_flags(dst);   /* own 变了，快路径判据要跟着变 */
    }
    if (dst->len && ((dst->key_own == 2 && ok == 1) || (dst->val_own == 2 && ov == 1)))
        dst->saw_heap = 1;
    int kr = dst->key_own;
    int vr = dst->val_own;
    dict_reserve(dst, dst->len + src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(kr, e.key);
        if (encoding == UPDATE_BOOL) {
            e.val = pa_dyn_bool(e.val);  /* immortal singleton */
        } else if (encoding == UPDATE_NONE) {
            e.val = pa_dyn_none();
        } else if (encoding == UPDATE_I2F) {
            double value = (double)e.val;
            memcpy(&e.val, &value, sizeof value);
        } else if (encoding == UPDATE_FLOAT) {
            /* Raw float values have no RC. Transfer the new box reference
               to the destination; do not retain or rewrite the source. */
            double value;
            memcpy(&value, &e.val, sizeof(value));
            e.val = pa_any_from_f64(value);
        } else {
            pa_own_inc(vr, e.val);
        }
        pa_dict_set(dst, e.key, e.val);
    }
}

void pa_dict_update(PyAdamasDict* dst, PyAdamasDict* src) {
    dict_update_impl(dst, src, UPDATE_RAW);
}

void pa_dict_update_f64(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_FLOAT);
}

void pa_dict_update_i2f(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_I2F);
}

void pa_dict_update_none(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_NONE);
}

void pa_dict_update_bool(PyAdamasDict* dst, PyAdamasDict* src) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    dict_update_impl(dst, src, UPDATE_BOOL);
}

/* 同 kind 的浅拷贝：所有权类别也复制过去，键值按需 retain。
   供 match 的 `**rest` 使用，随后再删掉显式匹配过的 key。 */
/* ── set 的原地集合运算（`s &= t` / `s -= t` / `s ^= t`）─────────────
   set 复用 dict（值恒 0），所以按键集合做交/差/对称差。遍历自己的键，
   命不命中 t 决定去留；删除走 pa_dict_remove（同 del d[k]）。
   键列表是快照（pa_dict_keys 新建），删除期间遍历安全。 */
/* Only a private staging table is modified until all keys convert. */
void pa_set_convert_keys(PyAdamasDict* dst, PyAdamasDict* src, int64_t flags) {
    PA_PIN_SCOPE(dst);
    PA_PIN_SCOPE(src);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        int64_t key = src->entries[i].key;
        if (flags < 0) {
            double value = pa_any_to_f64(key);
            memcpy(&key, &value, sizeof value);
        } else {
            key = pa_dynamic_scalar(key, flags);
        }
        pa_dict_set(dst, key, 0);
    }
}

void pa_set_check_keys(PyAdamasDict* set, int64_t code) {
    for (int64_t i = set->head; i >= 0; i = set->entries[i].next) {
        int64_t k = set->entries[i].key;
        if (pa_any_type(k, PA_TAG_UNK) != code || (code == 2 && pa_unknown_is_heap(k)))
            pa_raise_c("TypeError", "set element does not match target type");
    }
}

void pa_set_intersect_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) return;
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

void pa_set_difference_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    PyAdamasList* ks = pa_dict_keys(s);
    if (!ks) return;
    pa_gc_pin(ks);
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(t, k)) pa_dict_remove(s, k, 1);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

void pa_set_symdiff_update(PyAdamasDict* s, PyAdamasDict* t) {
    if (s == t) {
        pa_dict_clear(s);
        return;
    }
    /* 趟一遍 t 就够：交集项从 s 删掉，差集项补进 s。s 独有的键不动
       —— 这正好是对称差（不能先删交集再从 t 补差集：补的时候那些键
       已经不在 s 里了，会被当成差集重新加回来）。 */
    PyAdamasList* ks = pa_dict_keys(t);
    if (!ks) return;
    pa_gc_pin(ks);
    int ko = (int)s->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (pa_dict_contains(s, k)) {
            pa_dict_remove(s, k, 1);
        } else {
            pa_own_inc(ko, k);
            pa_dict_set(s, k, 0);
        }
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
}

/* ── set 的非原地集合运算（`s | t` / `s & t` / `s - t` / `s ^ t`）──────
   返回新 set，左右操作数不动。set 复用 dict（值恒 0）。 */
PyAdamasDict* pa_set_union(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_dict_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_intersection(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_new(a->key_kind, a->key_own, 0, a->hash_slot, a->eq_slot);
    pa_gc_pin(out);
    PyAdamasList* ks = pa_dict_keys(a);
    pa_gc_pin(ks);
    int ko = (int)a->key_own;
    for (int64_t i = 0; i < ks->len; ++i) {
        int64_t k = ks->data[i];
        if (!pa_dict_contains(b, k)) continue;
        pa_own_inc(ko, k);
        pa_dict_set(out, k, 0);
    }
    pa_gc_unpin(ks);
    pa_rc_dec(ks);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_difference(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_difference_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_set_symdiff(PyAdamasDict* a, PyAdamasDict* b) {
    PyAdamasDict* out = pa_dict_copy(a);
    pa_gc_pin(out);
    pa_set_symdiff_update(out, b);
    pa_gc_unpin(out);
    return out;
}

PyAdamasDict* pa_dict_copy(PyAdamasDict* src) {
    PyAdamasDict* out = pa_dict_new(src->key_kind, src->key_own, src->val_own,
                                  src->hash_slot, src->eq_slot);
    // 键是类实例时 pa_dict_set 会调用户 __hash__/__eq__（还能再分配）；
    // out 只在本帧 C 局部变量里，用 RAII 守卫挂根。
    PA_PIN_SCOPE(out);
    out->default_factory = src->default_factory;
    out->flags |= (src->flags & DICT_F_MARKS);
    // 0.302：保守传播 sticky 标志（逐 entry 的 pa_dict_set 也会探针）。
    out->saw_heap = src->saw_heap;
    dict_reserve(out, src->len);
    for (int32_t i = src->head; i >= 0; i = src->entries[i].next) {
        PyAdamasDictEntry e = src->entries[i];
        pa_own_inc(src->key_own, e.key);
        pa_own_inc(src->val_own, e.val);
        pa_dict_set(out, e.key, e.val);
    }
    PA_PIN_RELEASE(out);
    return out;
}

/* dict(iterable)：元素是 (key, value) 二元组（PyAdamas 里 tuple 也是 list）。 */
PyAdamasDict* pa_dict_from_pairs(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                                 int64_t val_own, int64_t hash_slot, int64_t eq_slot) {
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, val_own, hash_slot, eq_slot);
    /* 同 pa_dict_copy：用户 __hash__ 可能在循环内分配，d 只在 C 局部变量里。 */
    pa_gc_pin(d);
    dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        PyAdamasList* pair = (PyAdamasList*)(uintptr_t)src->data[i];
        if (!pair || pair->len != 2) {
            // 抛异常会跳过临时栈接管：d 泄漏一张空表，可以接受。
            pa_raise_c("ValueError", "dictionary update sequence element has wrong length");
        }
        int64_t k = pair->data[0];
        int64_t v = pair->data[1];
        pa_own_inc(key_own, k);
        pa_own_inc(val_own, v);
        pa_dict_set(d, k, v);
    }
    pa_gc_unpin(d);
    return d;
}

PyAdamasDict* pa_set_from_list(PyAdamasList* src, int64_t key_kind, int64_t key_own,
                             int64_t hash_slot, int64_t eq_slot) {
    // 列表元素种类可能比声明的 key_own 更保守（推导不出来时是 2，未定型是
    // 3），取较大者；3 按 2 处理；4（全 float）与 0 同口径（非堆）。
    int sk = src->elem_kind == 3 ? 2 : list_own_kind(src->elem_kind);
    if (sk > key_own) key_own = sk;
    PyAdamasDict* d = pa_dict_new(key_kind, key_own, 0, hash_slot, eq_slot);
    /* 用户 __hash__ 可能在循环内分配，d 只在 C 局部变量里。 */
    pa_gc_pin(d);
    dict_reserve(d, src->len);
    for (int64_t i = 0; i < src->len; ++i) {
        int64_t k = src->data[i];
        pa_own_inc(key_own, k);
        pa_dict_set(d, k, 0);  // 重复 key 时 dict_set 会退掉这份多余引用
    }
    pa_gc_unpin(d);
    return d;
}

/* 找到并移除 key；返回 1 时 val_out 是原值。字典对 key/val 的引用：
   key 立即释放（调用方传的是借用），value 的所有权转交给调用方
   （pop 返回给 Python 层，由临时栈接管）。order 用末尾项填洞、entry 留
   墓碑，删除是摊还 O(1)，不再 memmove 和全表重建。 */
int dict_take(PyAdamasDict* d, int64_t key, int64_t* val_out) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e < 0) return 0;
    *val_out = d->entries[e].val;
    int64_t old_key = d->entries[e].key;
    dict_erase(d, e);
    pa_own_dec(d->key_own, old_key);
    return 1;
}

int64_t pa_dict_pop_dynamic(PyAdamasDict* d, int64_t key, int64_t fallback, int64_t box) {
    int64_t v;
    /* dict_take transfers the entry; the fallback remains caller-owned. */
    if (dict_take(d, key, &v)) return box < 0 ? v : pa_dynamic_scalar(v, box);
    pa_rc_inc_unknown(fallback);
    return fallback;
}

int64_t pa_dict_pop(PyAdamasDict* d, int64_t key, int64_t has_default, int64_t def) {
    int64_t v;
    if (!dict_take(d, key, &v)) {
        if (has_default) return def;
        pa_raise_c("KeyError", "key not found");
    }
    /* The default is transferred on a miss; consume it here on a hit. */
    if (has_default) pa_own_dec(d->val_own, def);
    return v;
}

PyAdamasList* pa_dict_popitem(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "popitem(): dictionary is empty");
    int64_t e = (int64_t)d->tail;
    PyAdamasDictEntry ent = d->entries[e];
    int tk = (d->key_own == 1 && d->val_own == 1)
                 ? 1
                 : ((d->key_own == 0 && d->val_own == 0) ? 0 : 2);
    PyAdamasList* tup = pa_list_new(2, tk);
    pa_own_inc(d->key_own, ent.key);
    pa_list_append(tup, ent.key, 2);
    pa_own_inc(d->val_own, ent.val);
    pa_list_append(tup, ent.val, 2);
    pa_own_dec(d->key_own, ent.key);
    pa_own_dec(d->val_own, ent.val);
    dict_erase(d, e);
    return tup;
}

/* set.pop()：移除并返回最后一个插入项（pyadamas 的确定性选择）。 */
int64_t pa_dict_pop_last(PyAdamasDict* d) {
    if (d->len == 0) pa_raise_c("KeyError", "pop from an empty set");
    int64_t e = (int64_t)d->tail;
    int64_t key = d->entries[e].key;
    dict_erase(d, e);
    return key;  /* 所有权转交给调用方 */
}

void pa_dict_remove(PyAdamasDict* d, int64_t key, int64_t missing_ok) {
    /* 版本号在真正摘掉一条时 +1（见下面的实现），这里先声明意图。 */
    int64_t v;
    if (!dict_take(d, key, &v)) {
        if (!missing_ok) pa_raise_c("KeyError", "key not found");
        return;
    }
    d->version++;   /* 键被摘掉：键集合变了 */
    pa_own_dec(d->val_own, v);
}

/* 迭代版本号：for/enumerate/zip 的守卫用它捕捉「大小不变但键变了」。 */
int64_t pa_dict_version(PyAdamasDict* d) { return d ? d->version : 0; }

void pa_dict_clear(PyAdamasDict* d) {
    if (d->len == 0 && d->itomb == 0) {
        d->saw_heap = 0;
        return;
    }
    /* P2 clear_peak + 重入边界：先把表摘成空表，再 dec 键值引用。
       - 稀疏时只清活项占用的索引槽；峰值容量保留（不 free/realloc），
         大表清空后反复填一小项不会每轮 memset 整张索引。
       - __del__ 里重入本表（读 len / 插新项）看到的是空表；新项从 nent
         或旧空闲链取槽，不会覆盖下面遍历的旧链（next 先读再 dec）。
       - 纯标量没有 RC 也没有回调，沿用旧快路径（nent/free_head 归零）；
         其余保留 nent，旧项遍历完再挂空闲链，避免每次清空 O(nent) 重建。 */
    const int no_rc = (d->key_own == 0 && d->val_own == 0) ||
                      (d->key_own == 2 && d->val_own == 2 && !d->saw_heap);
    const int32_t old_head = d->head;
    if ((int64_t)d->len * 16 <= d->icap && d->itomb == 0)
        dict_index_clear_sparse(d);
    else
        memset(d->index, 0, sizeof(int32_t) * (size_t)d->icap);
    d->saw_heap = 0;
    d->version++;
    d->len = 0;
    d->ord_len = 0;
    d->itomb = 0;
    d->head = -1;
    d->tail = -1;
    if (no_rc) {
        d->nent = 0;
        d->free_head = -1;
        return;
    }
    for (int32_t e = old_head; e >= 0; ) {
        int32_t next = d->entries[e].next;
        pa_own_dec(d->key_own, d->entries[e].key);
        pa_own_dec(d->val_own, d->entries[e].val);
        d->entries[e].key = d->free_head;
        d->free_head = e;
        e = next;
    }
}

/* `d[k] = d.get(k, def) + delta` 的融合版本。
 *
 * 这是词频统计 / 计数器最经典的写法，IR 里是三条指令：
 *     %a = call.rt pa_dict_get_or(d, k, def)
 *     %b = bin.add %a, delta
 *     call.rt pa_dict_set(d, k, %b)          (+ 两次 rc_inc)
 *
 * 每次 dict 操作都要算一次哈希 + 一次开放寻址探测。同一个 key 连续做
 * get 和 set，两次哈希完全是重复劳动（chash 缓存之后哈希本身便宜了，
 * 但 dict_lookup 的探测仍要做两遍）。
 *
 * 这里合成一次：算一次哈希、做一次查找，命中就原地改值，未命中就插入。
 *
 * **语义等价性**（必须逐条对上 pa_dict_get_or + pa_dict_set 的组合）：
 *   - 命中：新值 = 旧值 + delta，写回。旧值的引用要 dec（dict 不再持有它）；
 *     新值 val 由调用方持有并转移给 dict，**不再 inc**（省掉那对 inc/dec）。
 *   - 未命中：新值 = def + delta，插入。key 由调用方转移给 dict。
 *   - val 的堆标记沿用 d->val_own；key 沿用 d->key_own。
 *
 * 与分开调用的唯一行为差异是**求值顺序**：分开时 get 与 set 之间若有
 * 副作用（比如 delta 表达式抛异常）能看到中间状态。这里 delta 已经是
 * 算好的值，def 也是常量，没有可观测的中间状态。
 */
void pa_dict_bump(PyAdamasDict* d, int64_t key, int64_t def, int64_t delta) {
    int64_t h = dict_hash_key_inline(d, key);
    int64_t e = dict_lookup(d, key, h);
    if (e >= 0) {
        int64_t old = d->entries[e].val;
        /* 加法用整数语义 —— 与 IR 里 bin.add 在 unknown 类型上的处理一致
         * （gen_bin_int 直接 addq，不做运行时类型分派）。 */
        int64_t nv = old + delta;
        // 0.302：bump 命中路径直接写 val，不经 pa_dict_set —— 单独探针。
        if (!d->saw_heap && d->val_own == 2 && pa_unknown_is_heap(nv)) d->saw_heap = 1;
        d->entries[e].val = nv;
        pa_own_dec(d->val_own, old);
        return;
    }
    /* **新键要由 dict 持有引用。** 融合前的 IR 是
         RcInc(key); DictSet(d, key, val)
       融合把这两条都删了，所有权必须在这里补上，否则动态构造的键
       （b1 的日志字段、b5 的邮箱等）插入后立刻被调用方释放，留下
       悬空键指针，后续一次 rc_inc 就打到已释放对象。 */
    pa_own_inc(d->key_own, key);
    pa_dict_set(d, key, def + delta);
}
