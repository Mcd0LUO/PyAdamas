// backend/regalloc_temp.cpp —— 块内临时寄存器与跨块 vreg 提升
//
// 从 backend/regalloc.cpp 拆出（纯代码移动，函数体不变）：
// temp_reg_op_ok / assign_block_temp_regs / assign_global_vreg_regs /
// build_operand_caches / classify。块循环深度工具见 backend/regalloc_loop_depth.h。
#include <charconv>
#include "backend/impl.h"

#include "common/block_bitset.h"
#include "backend/regalloc_loop_depth.h"
#include "common/pa_format.h"
#include <algorithm>
#include <ranges>
#include <climits>

namespace pyadamas {

// regalloc_cls.cpp —— 操作数缓存与 ABI 分类（0.823 从 regalloc_temp.cpp 拆出）

void AsmGen::build_operand_caches() {
        block_labels_.resize(f_->blocks.size());
        const std::string bp = num_label(".Lf", fi_);
        for (size_t i = 0; i < block_labels_.size(); ++i) {
            char buf[24];
            auto r = std::to_chars(buf, buf + sizeof buf, i);
            block_labels_[i] = bp + "_b";
            block_labels_[i].append(buf, r.ptr);
        }
        vreg_mem_.resize(f_->vreg_ty.size());
        for (size_t r = 0; r < vreg_mem_.size(); ++r)
            vreg_mem_[r] = pa_format("{}(%rsp)", vreg_off(static_cast<VReg>(r)));
        smem_cache_.resize(f_->slot_ty.size());
        for (size_t s = 0; s < smem_cache_.size(); ++s)
            smem_cache_[s] = pa_format("{}(%rsp)", slot_off(static_cast<int>(s)));
        gen_smem_cache_.resize(f_->slot_ty.size());
        for (size_t s = 0; s < gen_smem_cache_.size(); ++s)
            gen_smem_cache_[s] =
                pa_format("{}(%r15)", 8 * (kGenHeader + static_cast<int>(s)));
        // P3：平行 tag 区操作数缓存（设计 §3.2）。必须在 tag 字分配
        // （emit_function 开头）与 layout_frame 之后构建。
        tag_.vreg_tag_mem.assign(f_->vreg_ty.size(), std::string());
        tag_.slot_tag_mem.assign(f_->slot_ty.size(), std::string());
        for (size_t v = 0; v < tag_.vreg_tag.size(); ++v)
            if (tag_.vreg_tag[v] >= 0)
                tag_.vreg_tag_mem[v] = pa_format("{}(%rsp)", tag_off(tag_.vreg_tag[v]));
        for (size_t s = 0; s < tag_.slot_tag.size(); ++s)
            if (tag_.slot_tag[s] >= 0)
                tag_.slot_tag_mem[s] = pa_format("{}(%rsp)", tag_off(tag_.slot_tag[s]));
    }

// ── 函数 ────────────────────────────────────────────────────
std::vector<ArgLoc> AsmGen::classify(const std::vector<TypePtr>& types) const {
        std::vector<ArgLoc> locs(types.size());
        int gi = 0, fi = 0, sp = 0;
        // Win64 按位置分配：第 i 个实参固定占第 i 个槽，与类型无关，
        // 浮点实参在第 i 个位置就用 xmmI；SysV 按类型分计数，两套独立序列。
        const bool pos = target_abi().positional_args;
        for (size_t i = 0; i < types.size(); ++i) {
            bool fp = ir_is_float(types[i]);
            if (pos) {
                if (i < static_cast<size_t>(kMaxIntArgs()) &&
                    i < static_cast<size_t>(kMaxFpArgs())) {
                    locs[i].fp = fp;
                    locs[i].reg = static_cast<int>(i);
                } else {
                    locs[i].fp = fp;
                    locs[i].stack_off = out_base() + sp++ * 8;
                }
                continue;
            }
            if (fp && fi < kMaxFpArgs()) {
                locs[i].fp = true;
                locs[i].reg = fi++;
            } else if (!fp && gi < kMaxIntArgs()) {
                locs[i].fp = false;
                locs[i].reg = gi++;
            } else {
                locs[i].fp = fp;
                locs[i].stack_off = out_base() + sp++ * 8;
            }
        }
        return locs;
    }

}  // namespace pyadamas
