/* oob.c -- out-of-bounds write generator for the allocator debug switches.
 *
 * Why C: Python has no legal way to write out of bounds (list/string indexing is checked),
 * and cimport ptr/str params are the only entry to hand a raw pointer to C. This deliberately
 * corrupts memory past the PyAdamasStr char area:
 *   - canary mode: writes into the 32-byte guard band at the object tail -> panic on free;
 *   - guard mode: writes through to the following PROT_NONE page -> immediate SIGSEGV.
 * Only used by the demo; not part of the regular suite.
 */
#include <stddef.h>

/* Write n bytes of 0x5A starting at p (p is the char-area pointer of a str). */
void pa_memdbg_stomp(char* p, long off, long n) {
    long i;
    for (i = 0; i < n; ++i) p[off + i] = 0x5A;
}
