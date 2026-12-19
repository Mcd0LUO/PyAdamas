/* Force a publish while the owner is inside the first final release. */
#include "rt_internal.h"
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr, "%s:%d: %s\n", __FILE__, __LINE__, #x); abort(); } } while (0)
#ifdef _WIN32
static int set_env(const char* k, const char* v) { return _putenv_s(k, v); }
#else
static int set_env(const char* k, const char* v) { return setenv(k, v, 1); }
#endif

enum { N = 20000, PRODUCERS = 4 };
typedef struct Item { int id, owner; struct Item* child; } Item;
static Item* items[N];
static int seen[N + 4], released;
static pthread_barrier_t start, done;

static Item* make(int id) {
    Item* x = rc_alloc(sizeof(*x), NULL, NULL, PYADAMAS_RC_OBJ);
    *x = (Item){id, (int)pa_cur_m, NULL};
    return x;
}

static void rendezvous(pthread_barrier_t* b) {
    int r = pthread_barrier_wait(b);
    CHECK(r == 0 || r == PTHREAD_BARRIER_SERIAL_THREAD);
}

static void observe(void* p) {
    Item* x = p;
    CHECK(x->owner == pa_cur_m && x->id >= 0 && x->id < N + 4);
    CHECK(!seen[x->id]++);
    ++released;
    if (x->id == 0) {
        rendezvous(&start);
        rendezvous(&done);
        /* Do not recursively consume the newly published chain. */
        Item* nested = make(N);
        CHECK(released == 2);
        pa_rc_dec(nested);
    }
    if (x->child) pa_rc_dec(x->child);
}

static void* producer(void* arg) {
    int n = (int)(intptr_t)arg;
    pa_cur_m = n + 1;
    rendezvous(&start);
    for (int i = 128 + n; i < N; i += PRODUCERS) pa_rc_dec(items[i]);
    rendezvous(&done);
    return NULL;
}

int main(void) {
    CHECK(set_env("PYADAMAS_HEAP_PER_M", "1") == 0);
    CHECK(set_env("PYADAMAS_GC_THRESHOLD_MB", "512") == 0);
    pa_gc_init(NULL, 0, __builtin_frame_address(0));
    pa_rc_stats_init();
    pa_rc_atomic_enabled = 1;
    pa_rc_mode_refresh();
    pa_weak_hook = observe;

    /* Major GC may run before the next allocating safe point. */
    Item* only = make(N + 1);
    pa_cur_m = 1;
    pa_rc_dec(only);
    pa_cur_m = 0;
    pa_gc_collect();
    pa_heap_drain_all();
    CHECK(released == 1 && seen[N + 1]);

    for (int i = 0; i < N; ++i) items[i] = make(i);
    pa_cur_m = 1;
    for (int i = 0; i < 128; ++i) pa_rc_dec(items[i]);
    pa_cur_m = 0;
    CHECK(pthread_barrier_init(&start, NULL, PRODUCERS + 1) == 0);
    CHECK(pthread_barrier_init(&done, NULL, PRODUCERS + 1) == 0);
    pthread_t threads[PRODUCERS];
    for (int i = 0; i < PRODUCERS; ++i)
        CHECK(pthread_create(&threads[i], NULL, producer, (void*)(intptr_t)i) == 0);
    Item* child = make(N + 2);  /* Consume first batch only. */
    CHECK(released == 130);
    for (int i = 0; i < PRODUCERS; ++i) CHECK(pthread_join(threads[i], NULL) == 0);
    pthread_barrier_destroy(&start);
    pthread_barrier_destroy(&done);

    /* A later owner routes a child back to an owner already visited. */
    pa_cur_m = 1;
    Item* parent = make(N + 3);
    parent->child = child;
    pa_cur_m = 0;
    pa_rc_dec(parent);
    pa_heap_drain_all();
    CHECK(pa_cur_m == 0 && released == N + 4);
    for (int i = 0; i < N + 4; ++i) CHECK(seen[i] == 1);
    pa_weak_hook = NULL;
    pa_gc_shutdown();
    pa_rc_shutdown();
    puts("pending-free: 20004 unique final releases including nested and reverse delivery");
    return 0;
}
