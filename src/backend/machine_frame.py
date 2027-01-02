# Compiler shard (concatenation order defined in tools/selfhost_manifest.py).


class MachineFrame:
    def __init__(self, f: Func, total: int) -> None:
        abi: TargetABI = f.plan.abi
        full_total: int = f.n_named + f.n_vreg_slots + f.n_tag_words + f.rec_words
        saved_bytes: int = RT_WORD_BYTES * f.n_saved
        outgoing: int = f.out_bytes
        if abi.stack_align != 16 or abi.stack_slot != RT_WORD_BYTES or outgoing < 0 or outgoing % RT_WORD_BYTES != 0:
            raise ValueError("MachineFrame: invalid stack geometry")
        xmm_bytes: int = 16 * len(f.saved_xmms) if abi.win64 == 1 else 0
        if total < 0 or total > full_total or saved_bytes + outgoing + RT_WORD_BYTES * total + xmm_bytes + 16 > 2147483639:
            raise ValueError("MachineFrame: invalid frame extent")
        xmm_off: int = 0
        min_locals: int = RT_WORD_BYTES * total
        if xmm_bytes > 0:
            base_words: int = total - f.rec_words
            xmm_off = (outgoing + RT_WORD_BYTES * base_words + 15) & (0 - 16)
            min_locals = (xmm_off + xmm_bytes + RT_WORD_BYTES * f.rec_words) - outgoing
        locals_bytes: int = min_locals + ((RT_WORD_BYTES - saved_bytes - outgoing - min_locals) & 15)
        f.xmm_save_off = xmm_off
        pad_bytes: int = outgoing + locals_bytes
        total_bytes: int = saved_bytes + pad_bytes
        self.abi: TargetABI = abi
        self.total: int = total
        self.full_total: int = full_total
        self.compressed: int = 1 if total != full_total else 0
        self.slots: int = f.n_named
        self.spills: int = f.n_vreg_slots
        self.tags: int = f.n_tag_words
        self.record: int = f.rec_words
        self.outgoing: int = outgoing
        self.saved: int = f.n_saved
        self.align: int = abi.stack_align
        self.shadow: int = abi.shadow_space
        self.locals: int = locals_bytes
        self.pad: int = pad_bytes
        self.bytes: int = total_bytes
        self.objects: int = RT_WORD_BYTES * total
        self.align_pad: int = locals_bytes - RT_WORD_BYTES * total
        self.saved_bytes: int = saved_bytes
        f.locals = locals_bytes
        f.pad = pad_bytes
        f.bytes = total_bytes

    def verify(self, f: Func) -> None:
        abi: TargetABI = f.plan.abi
        if self.abi.name != abi.name or self.abi.stack_align != abi.stack_align or self.abi.shadow_space != abi.shadow_space:
            raise ValueError("MachineFrame: ABI mismatch")
        if self.align != 16 or self.align != abi.stack_align or abi.stack_slot != RT_WORD_BYTES:
            raise ValueError("MachineFrame: invalid alignment")
        if self.shadow != abi.shadow_space:
            raise ValueError("MachineFrame: invalid shadow space")
        if self.total < 0:
            raise ValueError("MachineFrame: negative stack object words")
        if f.n_named < 0 or f.n_vreg_slots < 0 or f.n_tag_words < 0 or f.rec_words < 0:
            raise ValueError("MachineFrame: negative stack object count")
        if (self.slots != f.n_named or self.spills != f.n_vreg_slots or
                self.tags != f.n_tag_words or self.record != f.rec_words):
            raise ValueError("MachineFrame: stack object count mismatch")
        full_total: int = f.n_named + f.n_vreg_slots + f.n_tag_words + f.rec_words
        if self.full_total != full_total:
            raise ValueError("MachineFrame: full frame size mismatch")
        if self.total > full_total:
            raise ValueError("MachineFrame: stack object region overflow")
        expected_compressed: int = 1 if self.total != full_total else 0
        if self.compressed != expected_compressed:
            raise ValueError("MachineFrame: compressed flag mismatch")
        if self.outgoing != f.out_bytes:
            raise ValueError("MachineFrame: outgoing area mismatch")
        if self.outgoing < 0:
            raise ValueError("MachineFrame: negative outgoing area")
        if self.outgoing % abi.stack_align != 0:
            raise ValueError("MachineFrame: outgoing area misaligned")
        if self.saved != f.n_saved:
            raise ValueError("MachineFrame: saved register count mismatch")
        if f.n_saved < 0 or f.n_saved > abi.max_slot_regs:
            raise ValueError("MachineFrame: invalid saved register count")
        if len(f.saved_regs) != f.n_saved:
            raise ValueError("MachineFrame: saved register list mismatch")
        if f.is_gen == 1:
            if f.n_saved != 1 or f.saved_regs[0] != "%r15":
                raise ValueError("MachineFrame: generator must save only %r15")
            if f.rec_words != 0 or f.rec_entries != 0 or f.scan_words != 0:
                raise ValueError("MachineFrame: generator frame record must be empty")
            if (len(f.owned) != 0 or len(f.owned_unknown) != 0 or len(f.scan) != 0 or
                    len(f.scan_mask) != 0):
                raise ValueError("MachineFrame: generator frame scan must be empty")
        else:
            i: int = 0
            while i < f.n_saved:
                if f.saved_regs[i] != abi.slot_regs[i]:
                    raise ValueError("MachineFrame: illegal saved register " + f.saved_regs[i])
                i += 1
        if f.is_gen_wrapper == 1:
            if f.rec_words != 0 or f.rec_entries != 0 or f.scan_words != 0:
                raise ValueError("MachineFrame: generator wrapper record must be empty")
            if len(f.owned) != 0 or len(f.owned_unknown) != 0 or len(f.scan) != 0 or len(f.scan_mask) != 0:
                raise ValueError("MachineFrame: generator wrapper frame scan must be empty")
        # Win64 shadow is mandatory whenever the function actually calls.
        has_call: bool = False
        for bb in f.blocks:
            for ins in bb.insts:
                if ins.op in ("call.direct", "call.rt", "call.extern", "call", "vcall", "vcall.static", "super.vcall"):
                    has_call = True
                    break
            if has_call:
                break
        if abi.win64 == 1 and has_call and self.outgoing < abi.shadow_space:
            raise ValueError("MachineFrame: Win64 shadow space missing")
        # Recompute the complete layout from the verified inputs.
        saved_bytes: int = RT_WORD_BYTES * f.n_saved
        xmm_bytes: int = 16 * len(f.saved_xmms) if abi.win64 == 1 else 0
        min_p: int = RT_WORD_BYTES * self.total
        if xmm_bytes > 0:
            base_words_v: int = self.total - f.rec_words
            need_off: int = (self.outgoing + RT_WORD_BYTES * base_words_v + 15) & (0 - 16)
            if f.xmm_save_off != need_off or f.xmm_save_off % 16 != 0:
                raise ValueError("MachineFrame: misaligned Win64 XMM save area")
            min_p = (need_off + xmm_bytes + RT_WORD_BYTES * f.rec_words) - self.outgoing
        elif f.xmm_save_off != 0:
            raise ValueError("MachineFrame: unexpected Win64 XMM save offset")
        p: int = min_p
        while ((saved_bytes + self.outgoing + p) % abi.stack_align) != RT_WORD_BYTES:
            p += RT_WORD_BYTES
        if self.locals != p:
            raise ValueError("MachineFrame: locals area misaligned")
        if self.locals % RT_WORD_BYTES != 0:
            raise ValueError("MachineFrame: locals area not word aligned")
        if self.pad != self.outgoing + self.locals:
            raise ValueError("MachineFrame: pad mismatch")
        if self.bytes != saved_bytes + self.pad:
            raise ValueError("MachineFrame: frame size mismatch")
        if self.objects != RT_WORD_BYTES * self.total:
            raise ValueError("MachineFrame: object area mismatch")
        if self.align_pad != self.locals - RT_WORD_BYTES * self.total:
            raise ValueError("MachineFrame: alignment padding mismatch")
        extra_xmm: int = min_p - RT_WORD_BYTES * self.total
        if self.align_pad < extra_xmm or self.align_pad >= extra_xmm + self.align:
            raise ValueError("MachineFrame: invalid alignment padding")
        if self.saved_bytes != saved_bytes:
            raise ValueError("MachineFrame: saved area mismatch")
        if (self.bytes + RT_WORD_BYTES) % abi.stack_align != 0:
            raise ValueError("MachineFrame: CFA misaligned")
        if f.locals != self.locals or f.pad != self.pad or f.bytes != self.bytes:
            raise ValueError("MachineFrame: function layout fields mismatch")
        # Frame-record shape and scan bitmap consistency.
        if f.rec_entries < 0:
            raise ValueError("MachineFrame: negative frame record entries")
        if len(f.owned) != len(f.owned_unknown):
            raise ValueError("MachineFrame: owned/unknown mismatch")
        if f.rec_words == 0:
            if (f.rec_entries != 0 or len(f.owned) != 0 or len(f.scan) != 0 or
                    f.scan_words != 0 or len(f.scan_mask) != 0):
                raise ValueError("MachineFrame: unexpected frame record data")
        else:
            if self.compressed:
                raise ValueError("MachineFrame: compressed GC frame")
            if f.rec_words < RT_FRAME_SLOTS:
                raise ValueError("MachineFrame: truncated frame record")
            if f.rec_entries == 0 and f.scan_words == 0:
                raise ValueError("MachineFrame: empty frame record")
            if f.rec_entries != len(f.owned) + len(f.scan):
                raise ValueError("MachineFrame: frame record entry mismatch")
            if f.rec_words != RT_FRAME_SLOTS + f.rec_entries:
                raise ValueError("MachineFrame: frame record size mismatch")
            if f.scan_words < 0 or f.scan_words > f.n_vreg_slots:
                raise ValueError("MachineFrame: invalid scan words")
            if f.scan_words != 0 and f.scan_words != f.n_vreg_slots:
                raise ValueError("MachineFrame: partial scan words")
            if len(f.scan_mask) != 0:
                if f.scan_words == 0:
                    raise ValueError("MachineFrame: scan mask without words")
                if len(f.scan_mask) != (f.scan_words + RT_MASK_BITS - 1) // RT_MASK_BITS:
                    raise ValueError("MachineFrame: scan mask size mismatch")
                tail: int = f.scan_words % RT_MASK_BITS
                if tail != 0 and (f.scan_mask[len(f.scan_mask) - 1] >> tail) != 0:
                    raise ValueError("MachineFrame: scan mask outside spill area")
        # Unwind dereferences each slot once. A register or repeated address
        # (even across owned and scan-only lists) is not a valid root.
        if f.rec_entries > 0:
            if len(f.slot_reg) != f.n_named:
                raise ValueError("MachineFrame: missing root homes")
            seen: list[int] = zero_list(f.n_named)
            for item in f.owned:
                self.verify_root(f, seen, item)
            for item in f.scan:
                self.verify_root(f, seen, item)
        for item in f.owned_unknown:
            if item != 0 and item != 1:
                raise ValueError("MachineFrame: invalid owned-unknown flag")
        # Vreg spill homes must index the allocated spill area.
        if f.nv < 0 or len(f.vreg_slot) != f.nv:
            raise ValueError("MachineFrame: spill table mismatch")
        managed: bool = f.is_gen == 0 and f.is_gen_wrapper == 0
        if managed and len(f.vtypes) != f.nv:
            raise ValueError("MachineFrame: root type table mismatch")
        base: int = 0
        if managed and f.plan.opt2 == 1:
            check_frame_facts(f.frame)
            check_inline_facts(f.inlined)
            base = len(f.frame.maybe_ptr)
        v: int = 0
        while v < len(f.vreg_slot):
            home: int = f.vreg_slot[v]
            if home < 0 or home >= f.n_vreg_slots:
                raise ValueError("MachineFrame: spill slot out of range")
            # A null mask with scan_words scans the whole range. Otherwise
            # cover all possible pointers, including deleted and inline defs.
            if managed and (ty_maybe_pointer(f.vtypes[v]) or (v < base and f.frame.maybe_ptr[v] == 1)):
                self.verify_scan_home(f, home)
            v += 1
        if managed and f.plan.opt2 == 1:
            if len(f.inlined.vregs) != len(f.inlined.maybe_ptr):
                raise ValueError("MachineFrame: inline root table mismatch")
            for j, target in enumerate(f.inlined.vregs):
                if base <= target and target < f.nv and f.inlined.maybe_ptr[j] == 1:
                    self.verify_scan_home(f, f.vreg_slot[target])

    def verify_root(self, f: Func, seen: list[int], slot: int) -> None:
        if slot < 0 or slot >= f.n_named:
            raise ValueError("MachineFrame: frame record slot out of range")
        if seen[slot] or f.slot_reg[slot] != "":
            raise ValueError("MachineFrame: duplicate or register-only root")
        seen[slot] = 1

    def verify_scan_home(self, f: Func, home: int) -> None:
        if home >= f.scan_words:
            raise ValueError("MachineFrame: missing temporary root")
        if f.scan_mask and (f.scan_mask[home // RT_MASK_BITS] & (1 << (home % RT_MASK_BITS))) == 0:
            raise ValueError("MachineFrame: scan mask missing temporary root")
