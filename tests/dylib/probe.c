/* probe.c -- dylib (dlopen/dlsym) end-to-end test library
 *
 * Build instructions (tests/run/dylib_dlopen_symbols.py runs the same command via subprocess):
 *   cc -shared -fPIC -O2 tests/dylib/probe.c -o <out>.so
 * Then on the pyadamas side:
 *   import dylib
 *   lib = dylib.load("<out>.so")
 *   lib.probe_add(2, 3)
 *
 * Signatures deliberately cover: int/int->int, double->double, mixed int/str, char* return
 * (needs a str annotation), C float (lazy-call contract passes double; float marshaling uses
 * cimport float32, see c_float32_marshaling.py).
 */
#include <stdint.h>
#include <string.h>

#ifdef _WIN32
#define PROBE_API __declspec(dllexport)
#else
#define PROBE_API
#endif

PROBE_API int64_t probe_add(int64_t a, int64_t b) { return a + b; }
PROBE_API double probe_scale(double x) { return x * 2.5; }
PROBE_API int64_t probe_mix(int64_t n, const char* s) { return n + (int64_t)strlen(s); }
PROBE_API const char* probe_greet(const char* s) { return s; }
