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
        line(pa_format("{}:", shim_label(fi)));
        if (gnu_cfi()) line(".cfi_startproc");

        const int n = static_cast<int>(f.params.size());
        std::vector<TypePtr> ptypes;
        ptypes.reserve(f.params.size());
        for (auto& p : f.params) ptypes.push_back(p.ty);

        // 快路径：签名里没有浮点。此时真实入口本来就按「第 i 个实参进第 i 个
        // 整型寄存器、返回值在 %rax」收，与统一约定逐位相同 —— 直接跳过去即可，
        // 省掉一次 call/ret。这是绝大多数函数的情形（202 个用例里 2180 个 shim
        // 中绝大多数属于此类）。
        bool any_fp = ir_is_float(f.ret);
        for (const auto& t : ptypes)
            if (ir_is_float(t)) any_fp = true;
        if (!any_fp) {
            // 跳转前不需要动栈：真实入口看到的栈状态与直接调用它时完全一致。
            line(pa_format("jmp {}", entry_ref(fi)));
            if (gnu_cfi()) line(".cfi_endproc");
            return;
        }

        // 慢路径：需要真正的重排（签名含浮点，或参数超过 6 个有栈上实参）。
        //
        // 统一约定把第 i 个实参放在第 i 个整型寄存器（前 6 个）或溢出区
        // out_base + (i-6)*8（其余）。真实 ABI 则是「整型/浮点各自计数、
        // 超出各自寄存器数的走栈」。两者在含浮点时不兼容，所以这里要重排。
        //
        // 临时区布局：
        //   [0, 8*n)          统一约定传来的 n 个实参（前 6 个从寄存器落栈，
        //                     其余本来就在调用者的溢出区，这里一并搬进来）
        //   [8*n, 8*n+8*sp)   真实 ABI 的栈传参区（sp = 走栈的实参个数）
        // 重排完成后 rsp 调整到让 [8*n] 正好落在被调方期望的栈传参起点。
        auto locs = classify(ptypes);
        int nstack = 0;
        for (const auto& l : locs)
            if (l.stack_off >= 0) ++nstack;
        const int spill = 8 * n;
        const int stack_bytes = 8 * nstack;
        // 让 **call 那一刻** 的 rsp ≡ 0 mod 16。
        //
        // 这里的序列是：subq tmp → addq spill → call。入口 rsp ≡ 8，
        // 所以要求 (8 - tmp + spill) ≡ 0 (mod 16)，即 tmp ≡ spill+8 (mod 16)。
        //
        // 原来写的是 tmp = align16(spill + stack_bytes) + 8，只保证了
        // 「subq 之后、addq spill 之前」是 16 对齐；一旦 spill ≡ 8（n 为奇数），
        // addq spill 就把 rsp 又推成 ≡ 8，call 时被调方看到 ≡ 0 —— 违反 ABI。
        //
        // 后果：gcc 15 的运行时函数在对齐溢出 xmm 时用 movaps，直接 #GP。
        // 实测 24_async 里 float_one_32（1 个 float 参数 → spill=8）就是这样崩的。
        // n 为偶数时 spill 是 16 的倍数，恰好没暴露，所以这个 bug 藏了很久。
        int tmp = ((spill + stack_bytes + 15) & ~15);
        while (((8 - tmp + spill) & 15) != 0) tmp += 8;
        line(pa_format("subq ${}, %rsp", tmp));
        if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp));
        // 1) 把所有实参搬到临时区 [0, 8*n)。
        for (int i = 0; i < n; ++i) {
            if (i < kMaxIntArgs()) {
                emit2("movq", arg_reg_i(i), pa_format("{}(%rsp)", 8 * i));
            } else {
                // 溢出实参：调用者放在 out_base + (i-6)*8（相对它执行 call 时
                // 的 rsp）。**必须 +8**：call 压入了返回地址，所以进入 shim 时
                // 调用者的溢出区整体后移 8 字节。
                //
                // 漏掉这个 +8 的后果：读到返回地址当第 1 个溢出实参，真正的
                // 溢出区整体错位一格，最后一个实参永远读不到 —— 实测 10 个
                // float 参数时 10.1 丢失（输出 49.5 而非 59.6）。
                line(pa_format("movq {}(%rsp), %rax",
                                 tmp + 8 + out_base() + (i - kMaxIntArgs()) * 8));
                line(pa_format("movq %rax, {}(%rsp)", 8 * i));
            }
        }
        // 2) 按真实 ABI 重排到寄存器与栈传参区。
        int sslot = 0;
        for (int i = 0; i < n; ++i) {
            const auto& l = locs[static_cast<size_t>(i)];
            if (l.stack_off >= 0) {
                line(pa_format("movq {}(%rsp), %rax", 8 * i));
                line(pa_format("movq %rax, {}(%rsp)", spill + sslot * 8));
                ++sslot;
                continue;
            }
            if (l.fp) {
                line(pa_format("movsd {}(%rsp), %xmm{}", 8 * i, l.reg));
            } else {
                emit2("movq", pa_format("{}(%rsp)", 8 * i), arg_reg_i(l.reg));
            }
        }
        // 闭包环境指针：调用方已放在 %r10，临时区搬运不碰它，直接沿用。

        // 栈传参区必须紧贴 call 的返回地址：把 rsp 抬到 spill 处。
        // （重排后的栈实参在 [spill, spill+stack_bytes)，正好是 call 前
        //  被调方看到的 (rsp+8) 起。）
        if (spill > 0) {
            line(pa_format("addq ${}, %rsp", spill));
            if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp - spill));
        }

        line(pa_format("call {}", entry_ref(fi)));

        // 真实返回值 -> 统一约定：浮点在 %xmm0，搬到 %rax。
        if (ir_is_float(f.ret)) line("movq %xmm0, %rax");

        // 恢复 rsp：call 前抬了 spill，这里补回。
        if (spill > 0) {
            line(pa_format("subq ${}, %rsp", spill));
            if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8 + tmp));
        }
        line(pa_format("addq ${}, %rsp", tmp));
        if (gnu_cfi()) line(pa_format(".cfi_def_cfa_offset {}", 8));
        line("ret");
        if (gnu_cfi()) line(".cfi_endproc");
    }

}  // namespace pyadamas
