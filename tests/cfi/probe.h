#ifndef PYADAMAS_CFI_PROBE_H
#define PYADAMAS_CFI_PROBE_H

/* CFI probe: count how many frames can be unwound from the current frame (libgcc _Unwind_Backtrace). */
long probe_depth(void);

#endif
