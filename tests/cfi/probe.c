// CFI probe: walk up from the current frame using libgcc _Unwind_Backtrace.
// It only honors .eh_frame unwind rules and neither parses the prologue nor follows the rbp chain,
// so without CFI in generated code it stops at the first generated frame with depth 2.
#include "probe.h"

#include <unwind.h>

typedef struct {
    long n;
} Probe;

static _Unwind_Reason_Code probe_cb(struct _Unwind_Context *ctx, void *arg) {
    (void)ctx;
    Probe *p = (Probe *)arg;
    p->n++;
    return _URC_NO_REASON;
}

long probe_depth(void) {
    Probe p = {0};
    _Unwind_Backtrace(probe_cb, &p);
    return p.n;
}
