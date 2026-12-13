// backend/codegen.cpp —— IR → x86-64 汇编：数据段、函数遍历与总入口
#include <charconv>
#include "backend/impl.h"
#include "backend/codegen.h"
#include "backend/eh_emit.h"
#include "ir/module.h"  // fnv1a64：类元数据的稳定 cid（0.531）

#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <stdexcept>
#include "common/pa_format.h"
#include <unordered_map>
#include <ranges>

namespace pyadamas {

// codegen_eh.cpp —— EH 计划/表发射与顶层 generate_asm（0.805 从 codegen.cpp 拆出）

void AsmGen::prepare_eh_plan(const IRFunction& f, const std::string& fname) {
    tag_.eh_begin_labels.clear();
    tag_.eh_end_labels.clear();
    tag_.eh_lp_labels.clear();
    tag_.eh_begin_seq = tag_.eh_end_seq = tag_.eh_lp_seq = 0;
    eh_plan_active_ = false;
    if (!zero_cost_exc_ || f.eh_regions.empty() || !gnu_cfi()) return;
    // 预扫描顺序 = 块发射顺序 × 块内指令顺序；发射标记指令时按同样的顺序
    // 取标签，一一对应。这里同时记下每个标记的**物理位置**（marks 下标）：
    // 配对必须按位置/栈做，不能按「第 k 个 begin 配第 k 个 end」硬对 ——
    // 嵌套 try 的 begin 顺序是外→内、end 顺序是内→外，按索引会把外 begin
    // 指到第一个内 end/LP 上，相邻嵌套 try 随即串向下一个内层。
    struct EhMark {
        int kind;         // 0 = begin，1 = end，2 = landing pad
        std::size_t idx;  // 对应标签向量里的下标
    };
    std::vector<EhMark> marks;
    for (const auto& b : f.blocks)
        for (const auto& in : b.insts) {
            if (in.op == IrOp::EhBegin) {
                marks.push_back({0, tag_.eh_begin_labels.size()});
                tag_.eh_begin_labels.push_back(fresh_label("ehB"));
            } else if (in.op == IrOp::EhEnd) {
                marks.push_back({1, tag_.eh_end_labels.size()});
                tag_.eh_end_labels.push_back(fresh_label("ehE"));
            } else if (in.op == IrOp::EhLandingPad) {
                marks.push_back({2, tag_.eh_lp_labels.size()});
                tag_.eh_lp_labels.push_back(fresh_label("ehLP"));
            }
        }
    const size_t n_regions = tag_.eh_begin_labels.size();
    if (n_regions == 0 || tag_.eh_end_labels.size() != n_regions ||
        tag_.eh_lp_labels.size() != n_regions)
        throw std::logic_error("zero-cost EH: begin/end/landing-pad 标记数量不匹配");
    auto label_of = [&](const EhMark& m) -> const std::string& {
        if (m.kind == 0) return tag_.eh_begin_labels[m.idx];
        if (m.kind == 1) return tag_.eh_end_labels[m.idx];
        return tag_.eh_lp_labels[m.idx];
    };
    // 第一遍：按物理顺序用栈闭合 begin/end，并按 end 出现的顺序把 LP 配给
    // 对应的区域 —— 落点块总在自己的 end 之后、下一个 end 之前，两个序列
    // 同序（这就是「LP 顺序和 end 对应」）。
    std::vector<std::string> region_lp(n_regions);
    {
        std::vector<std::size_t> open;   // 尚未闭合的区域，内层在栈顶
        std::vector<std::size_t> ended;  // 已闭合、尚未配 LP 的区域（FIFO）
        std::size_t ended_head = 0;
        for (const auto& m : marks) {
            if (m.kind == 0) {
                open.push_back(m.idx);
            } else if (m.kind == 1) {
                if (open.empty())
                    throw std::logic_error("zero-cost EH: eh.end 多于 eh.begin");
                ended.push_back(open.back());
                open.pop_back();
            } else {
                if (ended_head >= ended.size())
                    throw std::logic_error("zero-cost EH: landing pad 早于对应的 eh.end");
                region_lp[ended[ended_head++]] = tag_.eh_lp_labels[m.idx];
            }
        }
        if (!open.empty()) throw std::logic_error("zero-cost EH: eh.begin 未闭合");
        if (ended_head != ended.size())
            throw std::logic_error("zero-cost EH: eh.end 缺少 landing pad");
    }
    // 第二遍：按物理位置切出**不相交的半开区间**，每段只归属当前最内层
    // 区域。嵌套时外层被内层切成若干段，各段仍用外层的 LP；内层结束后的
    // 代码（含其 landing pad 分发）回到外层继续覆盖，最外层结束后不再覆盖。
    // 段与段首尾相接且按起点升序，call-site 表因此天然有序。
    TagLower::EhPlanRec rec;
    rec.func_label = fname;
    {
        std::vector<std::size_t> open;  // 区域 id（begin 标签下标），内层在栈顶
        std::string seg;                // 当前段的起点标签
        for (const auto& m : marks) {
            if (m.kind == 2) continue;  // LP 只标记落点，不改变活动区域
            if (m.kind == 0) {
                if (!open.empty())
                    rec.ranges.push_back({seg, label_of(m), region_lp[open.back()]});
                open.push_back(m.idx);
                seg = label_of(m);
            } else {
                if (open.empty())
                    throw std::logic_error("zero-cost EH: eh.end 多于 eh.begin");
                rec.ranges.push_back({seg, label_of(m), region_lp[open.back()]});
                open.pop_back();
                seg = label_of(m);
            }
        }
        if (!open.empty()) throw std::logic_error("zero-cost EH: eh.begin 未闭合");
    }
    rec.lsda_index = static_cast<int>(tag_.eh_plans.size());
    tag_.eh_plans.push_back(std::move(rec));
    eh_plan_active_ = true;
}

void AsmGen::emit_eh_directives_for_current() {
    if (!eh_plan_active_ || tag_.eh_plans.empty()) return;
    const TagLower::EhPlanRec& rec = tag_.eh_plans.back();
    EhFuncPlan plan;
    plan.lsda_index = rec.lsda_index;
    plan.func_label = rec.func_label.c_str();
    for (const auto& rg : rec.ranges) {
        EhRange r;
        r.begin_label = rg.begin.c_str();
        r.end_label = rg.end.c_str();
        r.lp_label = rg.lp.c_str();
        r.is_handler = true;
        plan.ranges.push_back(r);
    }
    std::string text;
    emit_eh_func_directives(text, plan);
    emit_raw(text);
}

void AsmGen::emit_eh_tables() {
    if (tag_.eh_plans.empty()) return;
    std::string text;
    for (const auto& rec : tag_.eh_plans) {
        EhFuncPlan plan;
        plan.lsda_index = rec.lsda_index;
        plan.func_label = rec.func_label.c_str();
        for (const auto& rg : rec.ranges) {
            EhRange r;
            r.begin_label = rg.begin.c_str();
            r.end_label = rg.end.c_str();
            r.lp_label = rg.lp.c_str();
            r.is_handler = true;
            plan.ranges.push_back(r);
        }
        emit_eh_lsda(text, plan);
    }
    emit_eh_dwref(text);
    emit_raw(text);
}

std::string generate_asm(const IRModule& m, bool disable_unknown_index,
                         bool zero_cost_exc, bool index_readonly,
                         bool ra_opt,
                         bool inline_opt, bool type_tags, bool vect, bool needs_dynamic_big,
                         bool vect_fastfloat, bool inline_strdict, bool mir) {
    AsmGen g;
    // PYADAMAS_MIR_SELFTEST=1：verifier 自检（合法 MIR 通过、三类非法 MIR 被拒）。
    // 放在任何编译路径之前，只跑一次；失败即 abort，不让非法计划静默通过。
    static const bool selftest_ok = [] {
        const char* st = std::getenv("PYADAMAS_MIR_SELFTEST");
        if (!st || st[0] == '0' || st[0] == 0) return true;
        std::string err;
        if (!mir::selftest(&err)) {
            std::fprintf(stderr, "[mir] verifier selftest FAILED: %s\n", err.c_str());
            return false;
        }
        std::fprintf(stderr, "[mir] verifier selftest OK (valid accepted, 3 invalid rejected)\n");
        return true;
    }();
    if (!selftest_ok) std::abort();
    // Erased big keys (and UNK shadow tags) rely on the live RC index, even
    // if the module that creates the BigInt has no local dynamic operations.
    g.set_disable_unknown_index(disable_unknown_index && !needs_dynamic_big);
    g.set_index_readonly(index_readonly && !needs_dynamic_big);
    g.set_zero_cost_exc(zero_cost_exc);
    g.set_ra_opt(ra_opt);
    g.set_inline_opt(inline_opt);
    g.set_type_tags(type_tags);
    g.set_vect(vect);
    g.set_vect_fastfloat(vect_fastfloat);
    g.set_inline_strdict(inline_strdict);
    g.set_mir(mir);
    return g.gen(m);
}

}  // namespace pyadamas
