#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define N 14000
#define WORD_COUNT 16
#define WORDS_PER_ITER 400
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL
#define LCG_MOD 2147483648LL

static const char *WORDS[WORD_COUNT] = {
    "alpha", "beta", "gamma", "delta", "epsilon", "zeta", "eta", "theta",
    "iota", "kappa", "lambda", "mu", "nu", "xi", "omicron", "pi"
};

typedef struct {
    char word[32];
    long long count;
} Entry;

static unsigned long long fnv_text(unsigned long long h, const char *text) {
    for (const unsigned char *p = (const unsigned char *)text; *p; ++p) {
        h ^= *p;
        h *= FNV_PRIME;
        h &= 0xffffffffULL;
    }
    return h;
}

static int compare(const void *pa, const void *pb) {
    const Entry *a = pa;
    const Entry *b = pb;
    if (a->count != b->count) {
        return a->count > b->count ? -1 : 1;
    }
    return strcmp(a->word, b->word);
}

int main(void) {
    long long total_words = 0;
    unsigned long long entry_hash = FNV_OFFSET;
    unsigned long long top3_hash = FNV_OFFSET;
    Entry last[WORD_COUNT];
    int last_count = 0;

    for (long long seed = 0; seed < N; ++seed) {
        long long counts[WORD_COUNT] = {0};
        long long x = seed;
        for (int i = 0; i < WORDS_PER_ITER; ++i) {
            x = (x * 1103515245LL + 12345LL) % LCG_MOD;
            ++counts[x % WORD_COUNT];
        }
        total_words += WORDS_PER_ITER;

        Entry entries[WORD_COUNT];
        int count = 0;
        for (int i = 0; i < WORD_COUNT; ++i) {
            if (counts[i] > 0) {
                strcpy(entries[count].word, WORDS[i]);
                entries[count].count = counts[i];
                ++count;
            }
        }
        qsort(entries, count, sizeof(Entry), compare);
        memcpy(last, entries, count * sizeof(Entry));
        last_count = count;

        char line[96];
        for (int i = 0; i < count; ++i) {
            snprintf(line, sizeof(line), "%s,%lld\n",
                     entries[i].word, entries[i].count);
            entry_hash = fnv_text(entry_hash, line);
        }
        for (int i = 0; i < 3; ++i) {
            top3_hash = fnv_text(top3_hash, entries[i].word);
            top3_hash = fnv_text(top3_hash, "\n");
        }
    }

    printf("P36_WORDFREQ\nN=%d\nwords=%lld\nentry_hash=%08llx\n"
           "top3_hash=%08llx\nlast_count=%d\n",
           N, total_words, entry_hash, top3_hash, last_count);
    for (int i = 0; i < last_count; ++i) {
        printf("%s,%lld\n", last[i].word, last[i].count);
    }
    printf("\n");
    return 0;
}
