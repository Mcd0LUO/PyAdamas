// opt/intloop_bce_detail.h —— intloop_bce 系列 TU 共享的内部类型与声明
//
// R34（纯搬移，行为不变）：intloop_bce.cpp 2715 行按职责拆成 3 个 TU：
//   intloop_bce.cpp         配置谓词 / CFG 与循环体白名单分析 / R22 while BCE /
//                           R33 双 IV 对消 BCE / 版本化入口驱动
//   intloop_bce_ilv.cpp     bit1 ILV：仿射 IV 版本化（含 R2b 扩展）
//   intloop_bce_guard.cpp   ILV 守卫特化克隆（PYADAMAS_GUARD_SPEC/_ENTRY）
// 本头只聚合跨 TU 声明，不含语义；拆分前后 12 基准 + realistic 的 asm 逐字节一致。
#pragma once

#include "opt/detail.h"

#include <cstdint>
#include <unordered_map>
#include <vector>

namespace pyadamas {
namespace optdetail {

// 容器形状不变分析用的函数内 CFG（ILV / 双 IV BCE 共用）。
struct IlCfg {
    std::vector<std::vector<int>> succ;
    std::vector<std::vector<int>> pred;
    std::vector<char> reach;
};

// vreg 的定义点（单定义分析用；in 指向 fn.blocks 里的指令）。
struct IlDef {
    int block = -1;
    size_t pos = 0;
    const Inst* in = nullptr;
};

// ILV 入口守卫检查项：cmp(a cop b)。inv=1 表示「跨递归调用不变」，
// GUARD_SPEC 据此从克隆体里省掉该检查。
struct Check {
    VReg a;
    VReg b;
    CmpKind cop;
    bool inv = false;
};

// PYADAMAS_GUARD_SPEC/_ENTRY 的分析结果：插入守卫块之前算，插入之后发射。
struct IlvGuardSpec {
    bool active = false;
    std::vector<char> check_inv;
    std::vector<int> site_blocks;
    std::vector<int> site_pos;
    int n_inv = 0;
};

IlCfg il_build_cfg(const IRFunction& fn);
std::vector<std::vector<char>> il_compute_dom(const IlCfg& g);
bool il_rtfn_pure_scalar(RtFn f);
// 循环体指令白名单：可能改容器长度/跑用户代码的 op 必须额外证明形状不变。
bool il_loop_op_safe(const Inst& in, const std::vector<char>* shape_inert);

bool bce_ext_on();
bool ilv_guard_slim_on();
bool ilv_guard_v2_on();

// bit1 ILV 单循环入口：h 为循环头块，body/dom/is_header 由驱动预先算好。
bool version_bounds_affine_loop(IRFunction& fn, int h, const std::vector<char>& body,
                                const std::vector<std::vector<char>>& dom,
                                const std::vector<char>& is_header,
                                const std::vector<char>* shape_inert, bool allow_ext,
                                int self_fn, std::vector<GuardCloneReq>* clone_reqs);

// 守卫特化克隆：分析（插入守卫块之前调用）+ 发射（守卫/克隆块插入之后）。
IlvGuardSpec ilv_guard_spec_compute(const IRFunction& fn, int nb, bool ext, int self_fn,
                                    const std::vector<char>* shape_inert,
                                    const std::vector<Check>& checks,
                                    const std::vector<IlDef>& defs,
                                    const std::vector<int>& ndefs, size_t nv,
                                    const std::vector<char>& body,
                                    const std::vector<Inst>& gcompute,
                                    const std::vector<GuardCloneReq>* clone_reqs);
void ilv_guard_spec_emit(IRFunction& fn, int h, int check_base, int guard_idx,
                         const std::vector<Check>& checks,
                         std::unordered_map<int, int>& block_map,
                         const IlvGuardSpec& gspec, int self_fn,
                         std::vector<GuardCloneReq>* clone_reqs);

}  // namespace optdetail
}  // namespace pyadamas
