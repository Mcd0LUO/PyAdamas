#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define N 104000
#define STEPS 200
#define FNV_OFFSET 2166136261ULL
#define FNV_PRIME 16777619ULL

typedef struct {
    long long arrival;
    long long delay;
} Item;

typedef struct {
    long long done;
    unsigned long long dequeued_hash;
    int final_count;
    unsigned long long final_hash;
} Result;

static unsigned long long fnv_int(unsigned long long h, long long value) {
    char buf[32];
    int len = snprintf(buf, sizeof(buf), "%lld\n", value);
    for (int i = 0; i < len; ++i) {
        h ^= (unsigned char)buf[i];
        h *= FNV_PRIME;
        h &= 0xffffffffULL;
    }
    return h;
}

static Result simulate(void) {
    Item *pending = NULL;
    size_t count = 0, capacity = 0;
    long long done = 0;
    unsigned long long dequeued_hash = FNV_OFFSET;

    for (long long t = 0; t < STEPS; ++t) {
        if (t % 3 == 0) {
            if (count == capacity) {
                size_t next = capacity ? capacity * 2 : 8;
                Item *grown = realloc(pending, next * sizeof(Item));
                if (!grown) exit(2);
                pending = grown;
                capacity = next;
            }
            pending[count++] = (Item){t, 3 + (t % 4)};
        }

        size_t head = 0;
        while (head < count) {
            if (pending[head].arrival + pending[head].delay <= t) {
                ++done;
                dequeued_hash = fnv_int(dequeued_hash, pending[head].arrival);
                ++head;
            } else {
                break;
            }
        }

        if (head > 0) {
            size_t tail_count = count - head;
            Item *tail = NULL;
            if (tail_count) {
                tail = malloc(tail_count * sizeof(Item));
                if (!tail) exit(2);
                memcpy(tail, pending + head, tail_count * sizeof(Item));
            }
            free(pending);
            pending = tail;
            count = tail_count;
            capacity = tail_count;
            head = 0;
        }
    }

    unsigned long long final_hash = FNV_OFFSET;
    for (size_t i = 0; i < count; ++i) {
        final_hash = fnv_int(final_hash, pending[i].arrival);
    }
    free(pending);
    return (Result){done, dequeued_hash, (int)count, final_hash};
}

int main(void) {
    long long done_total = 0;
    int final_count_total = 0;
    unsigned long long dequeued_hash = FNV_OFFSET;
    unsigned long long final_hash = FNV_OFFSET;

    for (int r = 0; r < N; ++r) {
        Result result = simulate();
        done_total += result.done;
        final_count_total += result.final_count;
        dequeued_hash = result.dequeued_hash;
        final_hash = result.final_hash;
    }

    printf("P36_QUEUE\nN=%d\ndone=%lld\ndequeued_hash=%08llx\n"
           "final_count=%d\nfinal_hash=%08llx\n\n",
           N, done_total, dequeued_hash, final_count_total, final_hash);
    return 0;
}
