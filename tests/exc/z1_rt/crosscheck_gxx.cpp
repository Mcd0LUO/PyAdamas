// crosscheck_gxx.cpp -- use the real libstdc++ __gxx_personality_v0 to decide
// whether the upgraded handler LSDA in tests/exc/z1_rt/z1_step2.S is catch-all by ABI semantics.
//
// Adapted from tools/lsda_ref/crosscheck_m2/m2_driver.cpp (adaptation only; nothing under tools/ is modified):
//   - the fixture is built with -Wa,--defsym,Z1_CROSSCHECK=1 for the "only one C++ throw in the protected region" variant;
//   - the fixture CIE's 0x9b personality slot is filled at runtime with __gxx_personality_v0 (not pa_personality);
//   - the outer frame observes with a real C++ try/catch(int):
//       if the fixture frame is treated as a catch-all handler: landing pad runs once, exception is swallowed
//       (outer catch never sees 7), function returns normally -> exit 0;
//       if treated as cleanup (the old wrong semantics): landing pad runs once, exception continues,
//       outer catch sees 7 -> this program exits 1.
#include <cstdio>
#include <cstdint>
#include <unwind.h>

// Symbols referenced by the fixture .S (the single definition in this binary)
extern "C" {
void *z1_personality_slot = nullptr;
volatile int z1_step2_seen_lp = 0;
volatile uintptr_t z1_step2_seen_exc = 0;
}

extern "C" int z1_step2_fn();

static int cc_lp_calls;

// Called from the fixture landing pad (the fixture LSDA adds an lp=0 call-site entry for this call)
extern "C" void z1_note(int tag, uintptr_t exc) {
    (void)tag;
    (void)exc;
    ++cc_lp_calls;
}

// Called from the fixture protected region: a real C++ throw
extern "C" void z1_cxx_throw() {
    throw 7;
}

// The libstdc++ personality; the symbol lives in libstdc++.so
extern "C" _Unwind_Reason_Code __gxx_personality_v0(
    int version, _Unwind_Action actions, _Unwind_Exception_Class ex_class,
    struct _Unwind_Exception *exc, struct _Unwind_Context *ctx);

int main() {
    z1_personality_slot = (void *)&__gxx_personality_v0;
    int caught = 0;
    int rc = 0;
    try {
        rc = z1_step2_fn();
    } catch (int v) {
        caught = v;
    }
    std::fprintf(stderr,
                 "[crosscheck] caught=%d lp_calls=%d fn_ret=%d z1_lp_seen=%d\n",
                 caught, cc_lp_calls, rc, (int)z1_step2_seen_lp);
    // catch-all semantics: the exception is swallowed by the fixture landing pad (caught==0), LP runs exactly once
    return (caught == 0 && cc_lp_calls == 1 && z1_step2_seen_lp == 1) ? 0 : 1;
}
