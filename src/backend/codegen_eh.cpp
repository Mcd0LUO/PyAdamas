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
    // 取标签，一一对应。
    for (const auto& b : f.blocks)
        for (const auto& in : b.insts) {
            if (in.op == IrOp::EhBegin) tag_.eh_begin_labels.push_back(fresh_label("ehB"));
            else if (in.op == IrOp::EhEnd) tag_.eh_end_labels.push_back(fresh_label("ehE"));
            else if (in.op == IrOp::EhLandingPad)
                tag_.eh_lp_labels.push_back(fresh_label("ehLP"));
        }
    // 每个 EhBegin/EhEnd/EhLandingPad 三元组构成一条保护区（嵌套 try 有多条）。
    // 它们共用同一份 LSDA（多条 call-site 记录）与同一个 landing pad 分发入口。
    const size_t n_regions = tag_.eh_begin_labels.size();
    if (n_regions == 0 || tag_.eh_end_labels.size() != n_regions ||
        tag_.eh_lp_labels.size() != n_regions)
        throw std::logic_error("zero-cost EH: begin/end/landing-pad 标记数量不匹配");
    TagLower::EhPlanRec rec;
    rec.func_label = fname;
    for (size_t k = 0; k < n_regions; ++k)
        rec.ranges.push_back({tag_.eh_begin_labels[k], tag_.eh_end_labels[k], tag_.eh_lp_labels[k]});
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
