#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static const int N = 200000;

typedef struct {
    char key[8];
    int count;
    int used;
} MapEntry;

typedef struct {
    MapEntry *entries;
    size_t cap;
    size_t size;
} WordMap;

static uint64_t word_hash(const char *s) {
    uint64_t h = 1469598103934665603ULL;
    while (*s) {
        h ^= (unsigned char)*s++;
        h *= 1099511628211ULL;
    }
    return h;
}

static void wordmap_grow(WordMap *m) {
    size_t old_cap = m->cap;
    MapEntry *old = m->entries;
    m->cap = old_cap * 2;
    m->entries = calloc(m->cap, sizeof(MapEntry));
    if (!m->entries) exit(1);
    m->size = 0;
    for (size_t i = 0; i < old_cap; ++i) {
        if (old[i].used) {
            size_t idx = (size_t)(word_hash(old[i].key) & (m->cap - 1));
            while (m->entries[idx].used)
                idx = (idx + 1) & (m->cap - 1);
            m->entries[idx] = old[i];
            m->size += 1;
        }
    }
    free(old);
}

static void wordmap_init(WordMap *m) {
    m->cap = 16;
    m->size = 0;
    m->entries = calloc(m->cap, sizeof(MapEntry));
    if (!m->entries) exit(1);
}

static void wordmap_add(WordMap *m, const char *key) {
    if ((m->size + 1) * 2 >= m->cap)
        wordmap_grow(m);
    size_t idx = (size_t)(word_hash(key) & (m->cap - 1));
    while (m->entries[idx].used) {
        if (strcmp(m->entries[idx].key, key) == 0) {
            m->entries[idx].count += 1;
            return;
        }
        idx = (idx + 1) & (m->cap - 1);
    }
    snprintf(m->entries[idx].key, sizeof m->entries[idx].key, "%s", key);
    m->entries[idx].count = 1;
    m->entries[idx].used = 1;
    m->size += 1;
}

int main(void) {
    long long x = 12345;
    WordMap counts;
    wordmap_init(&counts);
    for (int i = 0; i < N; ++i) {
        x = (x * 1103515245LL + 12345) % 2147483648LL;
        char key[8];
        snprintf(key, sizeof key, "w%lld", x % 1000);
        wordmap_add(&counts, key);
    }
    size_t len = 0;
    long long total = 0;
    int best = 0;
    for (size_t i = 0; i < counts.cap; ++i) {
        if (counts.entries[i].used) {
            len += 1;
            total += counts.entries[i].count;
            if (counts.entries[i].count > best)
                best = counts.entries[i].count;
        }
    }
    printf("%zu %lld %d\n", len, total, best);
    free(counts.entries);
    return 0;
}

