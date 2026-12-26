# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).
# Module compilation chain (docs/arch/171-r73-selfhost-modules.md): imported modules
# use the same lowering as the entry module; differences:
#   1) top-level function name is __pa_init (returns None, not __pa_main/int);
#   2) __name__ global = module runtime name (not "__main__");
#   3) lang_gaps runtime gate is emitted only by the entry (process-wide switch);
#   4) no vt/gc/rc shutdown or global release on exit (process continues after module init).


def mod_lang_gaps_enable(m: IrMod, f: IrFn) -> None:
    # The entry module calls pa_lang_gaps_enable when lang_gaps is on.
    if m.identity.entry == 1 and m.facts.language_gaps == 1:
        e_call_rt_void(m, f, "pa_lang_gaps_enable", [])


def mod_entry_tail(m: IrMod, f0: IrFn) -> None:
    # Exit of the module top-level function (f0): module tail and return emission.
    if not fn_term(f0):
        # The entry returns int 0, an imported module returns None; allocate only the return register actually needed.
        retv: int = 0
        if m.identity.entry == 1:
            retv = e_const_int(m, f0, 0)
        else:
            retv = e_const_none(m, f0)
        if f0.rc_pushes > 0 and f0.fn_mark >= 0:
            rc_cleanup(m, f0, f0.fn_mark)
            f0.fn_mark_used = 1
        record_early_site(m, f0)
        release_heap_slots(m, f0)
        if m.identity.entry == 1:
            # Entry-only: vthread drain / global release / GC/RC shutdown (the process
            # must continue after module init; doing these would destroy globals on import).
            e_call_rt_void(m, f0, "pa_vt_shutdown", [])
            release_globals(m, f0)
            e_call_rt_void(m, f0, "pa_gc_shutdown", [])
            e_call_rt_void(m, f0, "pa_rc_shutdown", [])
        e_return(m, f0, retv)
    if f0.fn_mark_used == 1:
        # The top-level function entry mark has line 0 (IR dump `; int`/`; None` carries no @N).
        insert_fn_mark(f0, 0)


def mod_is_toplevel_label(m: IrMod, lbl: str) -> bool:
    return lbl == m.identity.label
