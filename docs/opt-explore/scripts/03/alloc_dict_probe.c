/* Standalone host allocator/hash-table probe for partition 03.
 * Not a PyAdamas runtime measurement: it only establishes native C baseline
 * costs on this machine. Build: gcc -O2 -std=c17 -Wall -Wextra alloc_dict_probe.c
 */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <windows.h>

#define N 1000000
#define DICT_N 3000000u
#define DICT_LOAD 2u

static double now_ns(void) {
    static LARGE_INTEGER freq;
    LARGE_INTEGER c;
    if (freq.QuadPart == 0) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&c);
    return (double)c.QuadPart * 1e9 / (double)freq.QuadPart;
}

static uint64_t mix64(uint64_t x) {
    x ^= x >> 30;
    x *= 0xbf58476d1ce4e5b9ULL;
    x ^= x >> 27;
    x *= 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

typedef struct {
    uint64_t hash, key, val;
    int32_t prev, next;
} Entry;

int main(void) {
    double t0, t1;
    volatile int sink = 0;

    t0 = now_ns();
    for (int i = 0; i < N; ++i) {
        char *p = malloc(64);
        if (!p) return 2;
        volatile char *vp = (volatile char *)p;
        vp[0] = (char)i;
        sink += vp[0];
        free(p);
    }
    t1 = now_ns();
    printf("malloc_free_64B_ns_per=%7.2f total_ms=%6.2f\n",
           (t1 - t0) / N, (t1 - t0) / 1e6);

    void **ps = malloc((size_t)N * sizeof(*ps));
    if (!ps) return 2;
    t0 = now_ns();
    for (int i = 0; i < N; ++i) {
        ps[i] = malloc(64);
        if (!ps[i]) return 2;
        volatile char *vp = (volatile char *)ps[i];
        vp[0] = (char)i;
        sink += vp[0];
    }
    t1 = now_ns();
    printf("malloc_keep_64B_ns_per=%7.2f total_ms=%6.2f\n",
           (t1 - t0) / N, (t1 - t0) / 1e6);

    t0 = now_ns();
    for (int i = 0; i < N; ++i) free(ps[i]);
    t1 = now_ns();
    printf("free_kept_64B_ns_per=%7.2f total_ms=%6.2f\n",
           (t1 - t0) / N, (t1 - t0) / 1e6);
    free(ps);

    enum { CACHE_N = 1024 };
    void *cache[CACHE_N] = {0};
    int count = 0;
    for (int i = 0; i < CACHE_N; ++i) cache[count++] = malloc(64);
    t0 = now_ns();
    for (int i = 0; i < N; ++i) {
        void *p = count ? cache[--count] : malloc(64);
        volatile char *vp = (volatile char *)p;
        vp[0] = (char)i;
        sink += vp[0];
        if (count < CACHE_N) cache[count++] = p;
        else free(p);
    }
    t1 = now_ns();
    printf("tls_cache_64B_ns_per=%7.2f total_ms=%6.2f\n",
           (t1 - t0) / N, (t1 - t0) / 1e6);
    while (count) free(cache[--count]);

    uint32_t icap = 8;
    while (icap < DICT_N * 3u / 2u) icap <<= 1;
    uint32_t ecap = 8;
    while (ecap < DICT_N) ecap <<= 1;
    Entry *entries = calloc(ecap, sizeof(*entries));
    uint32_t *index = calloc(icap, sizeof(*index));
    uint32_t *order = calloc(ecap, sizeof(*order));
    if (!entries || !index || !order) return 2;
    uint32_t nent = 0;
    uint64_t check = 0;

    t0 = now_ns();
    for (uint32_t i = 0; i < DICT_N; ++i) {
        uint64_t k = (uint64_t)i * 2654435761ULL;
        uint64_t h = mix64(k);
        if (!h) h = 1;
        uint32_t mask = icap - 1;
        uint32_t pos = (uint32_t)(h & mask);
        uint8_t tag = (uint8_t)(h >> 56);
        while (index[pos]) {
            uint32_t encoded = index[pos];
            if ((uint8_t)(encoded >> 24) == tag) {
                uint32_t e = (encoded & 0x00ffffffu) - 1u;
                if (entries[e].hash == h && entries[e].key == k) break;
            }
            pos = (pos + 1) & mask;
        }
        if (index[pos] == 0) {
            uint32_t e = nent++;
            entries[e].hash = h;
            entries[e].key = k;
            entries[e].val = (uint64_t)i * 3u + 1u;
            entries[e].prev = (int32_t)(e ? e - 1u : -1);
            entries[e].next = -1;
            if (e) entries[e - 1].next = (int32_t)e;
            order[e] = e;
            index[pos] = ((uint32_t)tag << 24) | (e + 1u);
        }
    }
    t1 = now_ns();
    for (uint32_t i = 0; i < nent; ++i) {
        check += (uint64_t)entries[i].prev + order[i];
    }
    printf("dict_insert_3m_ns_per=%7.2f total_ms=%6.2f icap=%u ecap=%u bytes=%llu\n",
           (t1 - t0) / DICT_N, (t1 - t0) / 1e6, icap, ecap,
           (unsigned long long)((uint64_t)ecap * (sizeof(Entry) + sizeof(uint32_t)) +
                                (uint64_t)icap * sizeof(uint32_t)));

    t0 = now_ns();
    for (uint32_t i = 0; i < DICT_N; ++i) {
        uint64_t k = (uint64_t)i * 2654435761ULL;
        uint64_t h = mix64(k);
        if (!h) h = 1;
        uint32_t mask = icap - 1;
        uint32_t pos = (uint32_t)(h & mask);
        uint8_t tag = (uint8_t)(h >> 56);
        while (index[pos]) {
            uint32_t encoded = index[pos];
            if ((uint8_t)(encoded >> 24) == tag) {
                uint32_t e = (encoded & 0x00ffffffu) - 1u;
                if (entries[e].hash == h && entries[e].key == k) {
                    check += entries[e].val;
                    break;
                }
            }
            pos = (pos + 1) & mask;
        }
    }
    t1 = now_ns();
    printf("dict_lookup_3m_ns_per=%7.2f total_ms=%6.2f check=%llu\n",
           (t1 - t0) / DICT_N, (t1 - t0) / 1e6,
           (unsigned long long)check);

    free(entries);
    free(index);
    free(order);
    return sink == 0x7fffffff ? 1 : 0;
}
