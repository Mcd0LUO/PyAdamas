/* The GNU ld wrapper is used only by the Linux regression executable. */
#include "rt_internal.h"

static int armed;
void* __real_malloc(size_t size);
void* __wrap_malloc(size_t size) {
    if (armed && size == 4096) return NULL;
    return __real_malloc(size);
}

int main(int argc, char** argv) {
    (void)argv;
    PyAdamasList* values = pa_list_new(256, 0);
    PyAdamasList* keys = pa_list_new(256, 0);
    for (int i = 0; i < 256; ++i) {
        pa_list_append(values, i, 0);
        pa_list_append(keys, -i, 0);
    }
    /* Allocate the manual inputs first. Neither API may sort by value or
       silently succeed when its permutation workspace cannot be allocated. */
    armed = 1;
    if (argc == 1) pa_list_sort_by_inplace(values, keys, 0, NULL);
    else (void)pa_list_sorted_by(values, keys, 0, NULL);
    return 0;
}
