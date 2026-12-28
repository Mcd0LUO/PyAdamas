/* Exception context, traceback and handler transitions. */
#pragma once
#include "rt_api_layout.h"

extern PA_MT_TLS PyAdamasHandler* handler_top;
/* Inline write avoids cross-TU call on every generator resume. */
extern void* pa_gen_owner;
static inline void pa_gen_set_handler_owner(void* g) { pa_gen_owner = g; }
/* Exception context depth; resume fast path checks it before calling pa_exc_unwind. */
extern PA_MT_TLS int64_t pa_exc_node_depth;

void pa_exc_trace_alloc(PyAdamasException* e);
void pa_exc_trace_move(PyAdamasException* e, const char* what, void* where);
void pa_exc_trace_free(PyAdamasException* e);
extern PA_MT_TLS PyAdamasFrame* pa_frame_top;
/* Unwind and release heap slots in frames strictly above target. */
void pa_frame_unwind(PyAdamasFrame* target);
/* Table-driven unwind: release frames with cfa <= target_cfa (see runtime/rt_eh.c). */
void pa_frame_unwind_to_cfa(uintptr_t target_cfa);
/* Debug line table registered at module entry for uncaught tracebacks. */
void pa_debug_register(const void* table);
void pa_print_traceback(void);
int pa_debug_lookup_pc(uintptr_t pc, const char** file, const char** func, int32_t* line);
/* Attach logical generator/coroutine frame on exception escape. */
void pa_trace_attach(PyAdamasException* e, void* gen_frame);
void pa_trace_print(const PyAdamasException* e);
PyAdamasTraceFrame* pa_trace_clone(const PyAdamasTraceFrame* f);
void pa_trace_free(PyAdamasTraceFrame* f);
/* Runtime gate (pa_lang_gaps_rt) for physical traceback capture/commit. */
extern int pa_lang_gaps_rt;
void pa_lang_gaps_enable(void);
/* Capture modes: NEW full chain; VALUE prepend prior chain; RERAISE drop innermost frame first. */
#define PA_CAP_NEW 0
#define PA_CAP_VALUE 1
#define PA_CAP_RERAISE 2
void pa_trace_capture(PyAdamasException* e, int mode);
/* Trim phys_extra to pa_frame_top->cfa and merge into phys on except entry. */
void pa_trace_commit(PyAdamasException* e);
/* sys.exc_info(): returns (type, value, tb) or (None, None, None). */
PyAdamasList* pa_exc_info(void);
/* __pa_tb_frames(tb): list[(file, line, func)], outermost first. */
PyAdamasList* pa_tb_frames(void* tb);
extern PA_MT_TLS PyAdamasException* pending_exc;
extern PA_MT_TLS PyAdamasException* current_exc;
/* Current rich exception instance; 0 if none. */
extern PA_MT_TLS void* current_exc_inst;
extern PA_MT_TLS PyAdamasExcSave* exc_save_top;
/* Optional owned args list for multi-arg exceptions (shared with rt_eh.c). */
extern PA_MT_TLS PyAdamasList* pending_exc_args;

/* Table-driven unwinding runtime glue (runtime/rt_eh.c):
   wraps exceptions in Itanium ABI _Unwind_Exception with a distinct class magic
   (separate from GNUCC++) so personality ignores foreign exceptions. */
#define PA_EH_EXC_CLASS ((uint64_t)0x504145585A320001ULL)  /* "PAEXZ2" + version 1 */
/* Return codes for pa_eh_throw; success transfers control to a landing pad. */
#define PA_EH_UNCAUGHT 1  /* _Unwind_RaiseException returned _URC_END_OF_STACK. */
#define PA_EH_FATAL 2     /* Unexpected unwinder fatal error. */
/* Takes ownership of e (must not also be pending_exc) and calls _Unwind_RaiseException. */
int pa_eh_throw(PyAdamasException* e);
void pa_eh_mark_payload(void);

/* Table-driven try region depth; > 0 causes exc_longjmp to unwind instead of longjmp. */
void pa_eh_enter(void);
void pa_eh_leave(void);
_Noreturn void pa_eh_raise(PyAdamasStr* type, PyAdamasStr* msg);
_Noreturn void pa_eh_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause);
_Noreturn void pa_eh_reraise(void);
_Noreturn void pa_eh_rethrow(void);
/* Called at setjmp-path function entry: returns and clears current pa_eh_depth. */
extern PA_MT_TLS int pa_eh_depth;
/* Landing-pad entry: restores pending_exc/current_exc_inst/pending_exc_args.
   Returns NULL for foreign exceptions. */
PyAdamasException* pa_eh_landing(void* unwound);
/* Idempotent landing-pad cleanup: frees only the unwind wrapper, not pending_exc. */
void pa_eh_done(void);
/* Active unwind wrapper not yet freed (debugging/assertions). */
extern PA_MT_TLS void* pa_eh_current;

void exc_free(PyAdamasException* e);
PyAdamasException* exc_new(const char* type, const char* msg);
PyAdamasException* pa_raise_prep(PyAdamasStr* type, PyAdamasStr* msg);
PyAdamasException* exc_clone(PyAdamasException* e);
const char* exc_parent(const char* name);
int exc_is_a(const char* child, const char* want);
int pa_exc_is_registered(const char* name);
void exc_print_uncaught(PyAdamasException* e);
/* PEP 479: convert escaping StopIteration (and subclasses) to RuntimeError in place. */
void pa_exc_pep479(PyAdamasException* e, const char* msg);
void pa_exc_generator_error(PyAdamasException* e, const char* msg);
_Noreturn void exc_longjmp(void);
void* pa_handler_push(void);
void pa_handler_leave(void* p);
void pa_handler_discard(void* p);
void pa_handler_suspend(void* p);
void pa_handler_rearm(void* p);
void pa_handler_free(void* p);
int64_t pa_exc_matches(PyAdamasStr* want);
PyAdamasStr* pa_exc_accept(void);
PyAdamasExcValue* pa_exc_accept_value(void);
PyAdamasExcValue* pa_exc_value_new(PyAdamasStr* type, PyAdamasStr* msg);
PyAdamasExcValue* pa_exc_value_from_exc(PyAdamasException* e);
PyAdamasException* pa_exc_from_value(PyAdamasExcValue* v);
void pa_raise_value(PyAdamasExcValue* v);
void pa_raise_value_from(PyAdamasExcValue* v, PyAdamasExcValue* cause);
/* Build/set globals/capture traceback without throwing (shared by longjmp and unwind paths). */
PyAdamasException* pa_raise_value_from_prep(PyAdamasExcValue* v, PyAdamasExcValue* cause);
PyAdamasExcValue* pa_exc_value_cause(PyAdamasExcValue* v);
PyAdamasExcValue* pa_exc_value_context(PyAdamasExcValue* v);
int64_t pa_exc_value_suppressed(PyAdamasExcValue* v);
int64_t pa_exc_explicit_cause(int64_t cause);
void pa_exc_chain_injected(PyAdamasException* raised);
void pa_exc_register(PyAdamasStr* child, PyAdamasStr* parent);
PyAdamasList* pa_exc_value_args(PyAdamasExcValue* v);
PyAdamasStr* pa_exc_value_str(PyAdamasExcValue* v);
PyAdamasStr* pa_exc_value_type_name(PyAdamasExcValue* v);
void pa_exc_done(void);
void pa_exc_unwind_handled(void);
void pa_exc_prepare_reraise(void);
void pa_exc_mark_saved(void);
void pa_exc_detach_values(void);
/* Generator/coroutine exception context switch: saves/restores current_exc and
   exc_save_top; leave unwinds only back to token. */
int64_t pa_exc_enter(int64_t* cur, int64_t* top);
void pa_exc_leave(int64_t* cur, int64_t* top, int64_t token);
int64_t pa_exc_depth(void);
void pa_exc_unwind(int64_t depth);
void pa_exc_clear(void);
PyAdamasStr* pa_exc_type_name(void);
PyAdamasStr* pa_exc_message(void);
void pa_raise(PyAdamasStr* type, PyAdamasStr* msg);
/* Same as pa_raise, but consumes ownership of type and msg. */
void pa_raise_own(PyAdamasStr* type, PyAdamasStr* msg);
_Noreturn void pa_raise_args(PyAdamasStr* type, PyAdamasList* args);
PyAdamasExcValue* pa_exc_value_new_args(PyAdamasStr* type, PyAdamasList* args);
void pa_reraise(void);
void pa_exc_reraise(void);
PyAdamasExcValue* pa_exc_take_value(void);
void pa_raise_instance(void* inst, PyAdamasStr* type); /* Throw rich exception instance (noreturn). */
/* Prepare rich exception instance without throwing (used by unwind path). */
PyAdamasException* pa_raise_instance_prep(void* inst, PyAdamasStr* type);
void* pa_exc_accept_instance(void);                      /* Extract rich exception instance on except, or 0 if none. */
void pa_exc_reraise_value_if(PyAdamasExcValue* v);
_Noreturn void pa_raise_c(const char* type, const char* msg);

void pa_panic(PyAdamasStr* msg);
void pa_panic_div0(void);
void pa_panic_overflow(void);

/* Exception context watermark save/load for vthread switches (rt_exc.c). */
void pa_exc_ctx_save(void** top, int64_t* depth);
void pa_exc_ctx_load(void* top, int64_t depth);
