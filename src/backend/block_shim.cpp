// backend/block.cpp —— 函数与基本块、融合与分支
#include <charconv>
#include "common/block_bitset.h"
#include <chrono>
#include <cstring>
#include "backend/impl.h"

#include <cctype>
#include "common/pa_format.h"
#include <algorithm>
#include <cstdlib>
#include <cstdio>
#include <climits>

namespace pyadamas {

// block_shim.cpp —— 单次使用/延迟常量/槽失效/闭包 shim（0.803 从 block.cpp 拆出）

bool AsmGen::single_use_in_block(VReg v) const {
        return v != kNoReg && v < use_count_.size() && use_count_[v] == 1 && !cross_block_[v];
    }

bool AsmGen::is_deferable_const(const Inst& in) const {
        if (in.dst == kNoReg) return false;
        // P3：unknown dst 的常量不折叠 —— 折叠会跳过 tag 字写入。
        if (tag_.tags_enabled && is_unk_ty(ty_of(in.dst))) return false;
        if (in.op == IrOp::ConstNone) return true;
        if (in.op != IrOp::ConstInt) return false;
        return in.imm >= INT32_MIN && in.imm <= INT32_MAX;
    }

void AsmGen::invalidate_slot(int slot) {
        if (slot < 0 || slot >= static_cast<int>(ra_.slot_reg.size())) return;
        const MOperand& r = ra_.slot_reg[slot];
        if (r.empty()) return;
        for (auto it = alias_.begin(); it != alias_.end();)
            it = (it->second.text == r.text) ? alias_.erase(it) : std::next(it);
    }

void AsmGen::emit_closure_shim(const IRFunction& f, int fi) {
        // 统一调用约定：第 i 个实参放第 i 个整型实参寄存器，返回值放 %rax。
        // 间接调用点常常不知道真实签名（实参静态类型是 unknown），只能按统一
        // 约定装填；由这一层按真实签名重排，返回时再把真实返回值搬回 %rax。
        //
        // 0.864（BUG_XMOD_CALLBACK）：float 在 unknown 域里必须装箱（CPYFLOAT）。
        // 调用点用两个 TLS 标志告诉本 shim 本次调用的表示：
        //   pa_dyn_argbox != 0：float 实参已按 unknown 域装箱（不是位模式）；
        //   pa_dyn_boxret != 0：调用点按 unknown 收返回值，float 返回值要装箱。
        // 两个标志在 shim 入口读入本地槽后立刻清零（被调函数体内的嵌套调用会复用它们）。
        line(pa_format("{}:", shim_label(fi)));
        if (gnu_cfi()) line(".cfi_startproc");

        const int n = static_cast<int>(f.params.size());
        std::vector<TypePtr> ptypes;
        ptypes.reserve(f.params.size());
        for (auto& p : f.params) ptypes.push_back(p.ty);

        // 快路径：签名里没有浮点。此时真实入口本来就按「第 i 个实参进第 i 个
        // 整型寄存器、返回值在 %rax」收，与统一约定逐位相同 —— 直接跳过去即可，
        // 省掉一次 call/ret。这是绝大多数函数的情形。
        bool any_fp = ir_is_float(f.ret);
        for (const auto& t : ptypes)
            if (ir_is_float(t)) any_fp = true;
        if (!any_fp) {
            // 0.908（C1）：调用点可能要求「double 位模式返回值」（赋给 float 目标、
            // 被调者签名未知）。此时不能直接尾跳：先调真实函数，再用 pa_any_to_f64
            // 把 int/其它 unknown 值统一转成 double（与 coerce 语义一致）。
            const std::string slow = ".Lshimfastf64" + pa_format("{}", fi);
            // 注意：%r10 是闭包 env，不能被借来放标志。
            line("movq " + tls_sym("pa_dyn_ret_f64") + ", %rax");
            line("movq $0, " + tls_sym("pa_dyn_ret_f64"));
            line("testq %rax, %rax");
            line(pa_format("jne {}", slow));
            line(pa_format("jmp {}", entry_ref(fi)));
            line(slow + ":");
            // Win64 的 call 必须预留 32B 影子空间；SysV out_base=0，产物逐字节不变。
            const int fast_pad = 8 + out_base();
            line(pa_format("subq ${}, %rsp", fast_pad));
            if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + fast_pad));
            line(pa_format("call {}", entry_ref(fi)));
            line(std::string("movq %rax, ") + arg_reg_i(0));
            line("call pa_any_to_f64");
            line("movq %xmm0, %rax");
            line(pa_format("addq ${}, %rsp", fast_pad));
            if (gnu_cfi()) {
                line(".cfi_def_cfa_offset 8");
                line(".cfi_endproc");
            }
            line("ret");
            return;
        }

        // 慢路径：需要真正的重排（签名含浮点，或参数超过 6 个有栈上实参）。
        auto locs = classify(ptypes);
        int nstack = 0;
        for (const auto& l : locs)
            if (l.stack_off >= 0) ++nstack;
        const int spill = 8 * n;
        const int stack_bytes = 8 * nstack;
        // Win64 的出参栈在 32B 影子空间之上；out_base 是 16 的倍数，不破坏对齐。
        int tmp = ((spill + out_base() + stack_bytes + 15) & ~15);
        while (((8 - tmp + spill) & 15) != 0) tmp += 8;
        // 0.864：多留 32 字节本地槽（%r10 / argbox / boxret），32 是 16 的倍数，
        // 不破坏上面的对齐约束。
        tmp += 32;
        line(pa_format("subq ${}, %rsp", tmp));
        if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp));
        // 本地槽：tmp-24 = %r10（闭包 env），tmp-16 = argbox，tmp-8 = boxret，
        // tmp-32 = ret_f64（0.908：调用点要 double 位模式返回值）。
        line(pa_format("movq %r10, {}(%rsp)", tmp - 24));
        line("movq " + tls_sym("pa_dyn_argbox") + ", %rax");
        line(pa_format("movq %rax, {}(%rsp)", tmp - 16));
        line("movq $0, " + tls_sym("pa_dyn_argbox"));
        line("movq " + tls_sym("pa_dyn_boxret") + ", %rax");
        line(pa_format("movq %rax, {}(%rsp)", tmp - 8));
        line("movq $0, " + tls_sym("pa_dyn_boxret"));
        line("movq " + tls_sym("pa_dyn_ret_f64") + ", %rax");
        line(pa_format("movq %rax, {}(%rsp)", tmp - 32));
        line("movq $0, " + tls_sym("pa_dyn_ret_f64"));
        // 1) 把所有实参搬到临时区 [0, 8*n)。
        for (int i = 0; i < n; ++i) {
            if (i < kMaxIntArgs()) {
                emit2("movq", arg_reg_i(i), pa_format("{}(%rsp)", 8 * i));
            } else {
                line(pa_format("movq {}(%rsp), %rax",
                                 tmp + 8 + out_base() + (i - kMaxIntArgs()) * 8));
                line(pa_format("movq %rax, {}(%rsp)", 8 * i));
            }
        }
        // 2) 若调用点按 unknown 域装箱了 float 实参，先逐槽解盒成 double 位模式。
        int fpad = (16 - ((8 - tmp) & 15)) & 15;
        const int spad = out_base() + fpad;  // 辅助调用前同样要预留影子空间
        bool any_fp_arg = false;
        for (int i = 0; i < n; ++i)
            if (locs[static_cast<size_t>(i)].fp) any_fp_arg = true;
        if (any_fp_arg) {
            const std::string skip = pa_format(".Lshimskip{}", fi);
            line(pa_format("movq {}(%rsp), %rax", tmp - 16));
            line("testq %rax, %rax");
            line(pa_format("je {}", skip));
            if (spad > 0) line(pa_format("subq ${}, %rsp", spad));
            for (int i = 0; i < n; ++i) {
                if (!locs[static_cast<size_t>(i)].fp) continue;
                line(pa_format("movq {}(%rsp), {}", spad + 8 * i, arg_reg_i(0)));
                line("call pa_dyn_unbox_f64");
                line(pa_format("movsd %xmm0, {}(%rsp)", spad + 8 * i));
            }
            if (spad > 0) line(pa_format("addq ${}, %rsp", spad));
            line(pa_format("{}:", skip));
        }
        // 3) 按真实 ABI 重排到寄存器与栈传参区；恢复闭包 env 指针。
        line(pa_format("movq {}(%rsp), %r10", tmp - 24));
        for (int i = 0; i < n; ++i) {
            const auto& l = locs[static_cast<size_t>(i)];
            if (l.stack_off >= 0) {
                line(pa_format("movq {}(%rsp), %rax", 8 * i));
                // l.stack_off 已含 out_base：Win64 在影子空间之上；SysV 值与旧 sslot 相同。
                line(pa_format("movq %rax, {}(%rsp)", spill + l.stack_off));
                continue;
            }
            if (l.fp) {
                line(pa_format("movsd {}(%rsp), %xmm{}", 8 * i, l.reg));
            } else {
                emit2("movq", pa_format("{}(%rsp)", 8 * i), arg_reg_i(l.reg));
            }
        }
        if (spill > 0) {
            line(pa_format("addq ${}, %rsp", spill));
            if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp - spill));
        }
        line(pa_format("call {}", entry_ref(fi)));
        // 先恢复 rsp（本地槽回到相对 %rsp 的固定偏移），再处理返回值。
        if (spill > 0) {
            line(pa_format("subq ${}, %rsp", spill));
            if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp));
        }
        if (ir_is_float(f.ret)) {
            line(pa_format("movq {}(%rsp), %r10", tmp - 8));
            line("testq %r10, %r10");
            line("je .Lshimraw" + pa_format("{}", fi));
            int bpad = out_base() + ((16 - ((8 - tmp) & 15)) & 15);
            if (bpad > 0) line(pa_format("subq ${}, %rsp", bpad));
            line("call pa_any_from_f64");
            if (bpad > 0) line(pa_format("addq ${}, %rsp", bpad));
            line("jmp .Lshimdone" + pa_format("{}", fi));
            line(".Lshimraw" + pa_format("{}", fi) + ":");
            line("movq %xmm0, %rax");
            line(".Lshimdone" + pa_format("{}", fi) + ":");
        }
        if (!ir_is_float(f.ret)) {
            // 0.908（C1）：调用点期望 float（例如 `xs[i] = f(...)` 且元素是 float），
            // shim 用 pa_any_to_f64 把 int/大整数/其它 unknown 值统一转成 double，
            // 与原来 `coerce(unknown→float)` 的语义一致。
            const std::string skip = ".Lshimrawret" + pa_format("{}", fi);
            line(pa_format("movq {}(%rsp), %r10", tmp - 32));
            line("testq %r10, %r10");
            line(pa_format("je {}", skip));
            line(std::string("movq %rax, ") + arg_reg_i(0));
            int rpad = out_base() + ((16 - ((8 - tmp) & 15)) & 15);
            if (rpad > 0) line(pa_format("subq ${}, %rsp", rpad));
            line("call pa_any_to_f64");
            if (rpad > 0) line(pa_format("addq ${}, %rsp", rpad));
            line("movq %xmm0, %rax");
            line(skip + ":");
        }
        line(pa_format("addq ${}, %rsp", tmp));
        if (gnu_cfi()) line(".cfi_def_cfa_offset 8");
        line("ret");
        if (gnu_cfi()) line(".cfi_endproc");
    }

}  // namespace pyadamas
