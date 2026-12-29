/* User __del__ hook wrapper closing runtime/rt_del.c (1/1 exports). */
#include "rt_internal.h"
#include <stdint.h>

extern int64_t kernel_rt_del_should_call(int64_t present, int64_t in_del);

#define MARK(fn) extern __typeof__(fn) pilot_##fn __attribute__((alias(#fn)))

void pa_instance_call_del(void* p) {
    if (!kernel_rt_del_should_call(p ? 1 : 0, pa_in_user_del ? 1 : 0)) return;
    void (*fn)(void*) = (void (*)(void*))pa_instance_dunder_fn(p, 3);
    if (!fn) return;
    pa_in_user_del = 1;
    fn(p);
    pa_in_user_del = 0;
}
MARK(pa_instance_call_del);
